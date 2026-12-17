"""Private A/B forms derived from a finalized experiment and its verified trials."""

import base64
import hmac
import json
import os
from importlib.resources import files
from itertools import product
from pathlib import Path
from typing import Literal, TextIO

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer

from . import visual
from .agent import Arm
from .engine import ARMS, Experiment, Trial
from .evaluators import parse_json
from .suite import StrictModel, Viewport

type Key = tuple[str, str, int, Arm]


class _Response(StrictModel):
    answer: str
    passed: bool | None


class BlindPair(StrictModel):
    pair_id: str
    prompt: str
    files: dict[str, str]
    expected_output: str
    criteria: list[str]
    modality: Literal["text", "visual"] = "text"
    viewports: list[Viewport] = Field(default_factory=list)
    A: _Response
    B: _Response

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.modality == "text":
            data.pop("modality", None)
        if not self.viewports:
            data.pop("viewports", None)
        return data


class _Review(StrictModel):
    version: int
    pairs: list[BlindPair]


def _response(actual: dict[Key, Trial], key: Key) -> _Response:
    trial = actual.get(key)
    if (
        trial is None
        or trial.error is not None
        or trial.answer is None
        or (trial.model, trial.task_id, trial.repeat, trial.arm) != key
    ):
        raise ValueError("Manual review requires complete pairs of successful responses.")
    return _Response(answer=trial.answer, passed=None)


def blind_form(
    plan: Experiment, actual: dict[Key, Trial], digest: str
) -> tuple[_Review, dict[str, tuple[Key, Key]]]:
    if not digest:
        raise ValueError("Review requires finalized evidence.")
    cases = plan.suite.author.cases if plan.suite.author else {}
    suite_hash = plan.suite.sha256
    pairs: list[BlindPair] = []
    keys: dict[str, tuple[Key, Key]] = {}
    for task in plan.suite.tasks:
        if not task.expect.manual:
            continue
        case = cases.get(task.id)
        rubric = (
            plan.suite.benchmark.rubrics.get(task.id)
            if plan.suite.benchmark
            else (plan.suite.generation.rubrics.get(task.id) if plan.suite.generation else None)
        )
        if case is None and rubric is None:
            raise ValueError("Manual review requires the original rubric.")
        for model, repeat in product(plan.models, range(1, plan.runs + 1)):
            identity = json.dumps([plan.id, suite_hash, model, task.id, repeat]).encode()
            token = hmac.digest(digest.encode(), identity, "sha256")
            # Keep the orientation bit out of the public ID. Bind even identical answers
            # to the original model, task and repeat without publishing their order.
            pair_id = token[1:].hex()
            left, right = ARMS if token[0] & 1 else ARMS[::-1]
            a: Key = (model, task.id, repeat, left)
            b: Key = (model, task.id, repeat, right)
            keys[pair_id] = (a, b)
            pairs.append(
                BlindPair(
                    pair_id=pair_id,
                    prompt=task.prompt,
                    files=task.files,
                    expected_output=case.expected_output if case else "",
                    criteria=rubric.criteria if rubric else cases[task.id].criteria,
                    modality=rubric.modality if rubric else "text",
                    viewports=list(rubric.viewports) if rubric else [],
                    A=_response(actual, a),
                    B=_response(actual, b),
                )
            )
    if not pairs:
        raise ValueError("No cases require manual review.")
    pairs.sort(key=lambda pair: pair.pair_id)
    return _Review(version=1, pairs=pairs), keys


def visual_review_path(path: Path) -> Path:
    """Companion offline gallery path for a private review sheet containing visual pairs."""
    expanded = path.expanduser()
    return expanded.with_name(f"{expanded.stem}.visual.html")


def _check_private_location(path: Path, plan: Experiment) -> Path:
    expanded = path.expanduser()
    dest = expanded.resolve()
    if (
        expanded.is_symlink()
        or dest.name.casefold() == "skill.md"
        or dest.is_relative_to(plan.skill.path.resolve())
        or any((parent / "SKILL.md").is_file() for parent in dest.parents)
    ):
        raise ValueError("Choose a new review file outside skill directories.")
    return expanded


def open_private(path: Path, plan: Experiment) -> TextIO:
    """Reserve a private file before collecting potentially billable reviews."""
    try:
        expanded = _check_private_location(path, plan)
        return open(
            expanded, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
        )
    except ValueError:
        raise
    except FileExistsError:
        raise ValueError("Review file already exists. Choose a new file.") from None
    except (OSError, RuntimeError):
        raise ValueError("Cannot create the private review file.") from None


def render_visual_pairs(
    pairs: list[BlindPair], *, timeout: int = visual.DEFAULT_TIMEOUT
) -> tuple[str, dict[str, tuple[visual.RenderedDocument, visual.RenderedDocument]]]:
    """Render every visual pair's A and B HTML in one isolated headless browser session."""
    visual_pairs = [pair for pair in pairs if pair.modality == "visual"]
    if not visual_pairs:
        raise ValueError("No visual pairs to render.")
    targets: dict[str, tuple[str, list[tuple[int, int]]]] = {}
    for pair in visual_pairs:
        vps = [(v.width, v.height) for v in pair.viewports]
        targets[f"{pair.pair_id}:A"] = (pair.A.answer, vps)
        targets[f"{pair.pair_id}:B"] = (pair.B.answer, vps)
    batch = visual.render_targets(targets, timeout=timeout)
    rendered = {
        pair.pair_id: (batch.results[f"{pair.pair_id}:A"], batch.results[f"{pair.pair_id}:B"])
        for pair in visual_pairs
    }
    return batch.renderer, rendered


def _gallery_side(doc: visual.RenderedDocument) -> dict:
    return {
        "status": doc.status,
        "captures": [
            {
                "metrics": cap.metrics.model_dump(),
                "data_url": "data:image/png;base64," + base64.b64encode(cap.png).decode("ascii"),
            }
            for cap in doc.captures
        ],
    }


def _write_visual_gallery(
    path: Path,
    plan: Experiment,
    form: _Review,
    renderer: str,
    rendered: dict[str, tuple[visual.RenderedDocument, visual.RenderedDocument]],
    review_filename: str,
) -> Path:
    template = files("skillabl8").joinpath("visual_review.html").read_text(encoding="utf-8")
    data = {
        "version": 1,
        "renderer": renderer,
        "review_filename": review_filename,
        "form": form.model_dump(),
        "renders": {
            pair_id: {"A": _gallery_side(left), "B": _gallery_side(right)}
            for pair_id, (left, right) in rendered.items()
        },
    }
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    page = template.replace("/*SKILLABL8_VISUAL_DATA*/", payload)
    with open_private(path, plan) as file:
        file.write(page)
    return path.expanduser().resolve()


def freeze_review(path: Path, plan: Experiment, actual: dict[Key, Trial], digest: str) -> Path:
    """Exclusively create a private review file, plus an offline visual gallery when needed."""
    form, _ = blind_form(plan, actual, digest)
    has_visual = any(pair.modality == "visual" for pair in form.pairs)
    if not has_visual:
        with open_private(path, plan) as file:
            file.write(form.model_dump_json(indent=2) + "\n")
        return path.expanduser().resolve()

    gallery = visual_review_path(path)
    expanded = _check_private_location(path, plan)
    gallery_expanded = _check_private_location(gallery, plan)
    if expanded.resolve() == gallery_expanded.resolve():
        raise ValueError("Choose a review filename distinct from its .visual.html gallery.")
    if expanded.exists() or gallery_expanded.exists():
        raise ValueError("Review file already exists. Choose a new file.")
    renderer, rendered = render_visual_pairs(form.pairs)
    created = False
    try:
        with open_private(expanded, plan) as file:
            file.write(form.model_dump_json(indent=2) + "\n")
        created = True
        _write_visual_gallery(gallery_expanded, plan, form, renderer, rendered, expanded.name)
    except Exception:
        if created:
            expanded.unlink(missing_ok=True)
        raise
    return expanded.resolve()


def read_review(
    path: Path, plan: Experiment, actual: dict[Key, Trial], digest: str
) -> dict[Key, bool]:
    """Rebuild all evidence locally. Only the two booleans per pair are editable."""
    original, keys = blind_form(plan, actual, digest)
    try:
        path = path.expanduser()
        if not path.is_file():
            raise ValueError
        submitted = _Review.model_validate(parse_json(path.read_text(encoding="utf-8")))
    except (OSError, RuntimeError, ValueError):
        raise ValueError(
            "Invalid review file. Fill each passed field with true or false."
        ) from None
    marks: list[tuple[bool, bool]] = []
    for pair in submitted.pairs:
        if pair.A.passed is None or pair.B.passed is None:
            raise ValueError("Incomplete review. Fill each passed field with true or false.")
        marks.append((pair.A.passed, pair.B.passed))
        pair.A.passed = pair.B.passed = None
    if submitted != original:
        raise ValueError("Review does not match the original experiment and responses.")
    scores: dict[Key, bool] = {}
    for pair, grades in zip(original.pairs, marks, strict=True):
        a, b = keys[pair.pair_id]
        scores[a], scores[b] = grades
    return scores
