"""Opt-in, order-balanced judging of frozen responses. Never change trials."""

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import Field, SerializerFunctionWrapHandler, TypeAdapter, model_serializer

from . import judge_provider, providers, visual
from .author_review import BlindPair, Key, blind_form, open_private, render_visual_pairs
from .engine import Experiment, Trial
from .evaluators import parse_json
from .judge_verdict import Verdict, reconcile, validate_verdict, validate_visual_verdict
from .suite import Fingerprint, GeneratorID, StrictModel, _model_key

type Failure = Literal[
    "refused", "provider_error", "invalid_response", "model_changed", "interrupted"
]
type Status = Literal["plan", "complete", "partial"]
type Outcome = Literal["scored", "uncertain", "disagreement", "unfinished"]
_MODEL = TypeAdapter(GeneratorID)


class JudgeSummary(StrictModel):
    """Only aggregate data may enter a terminal, JSON report or public HTML."""

    run_id: str
    status: Status
    model: GeneratorID
    resolved_model: GeneratorID | None
    pairs: int
    visual_pairs: int = 0
    renderer: str | None = None
    scored_pairs: int
    pending_pairs: int
    uncertain_pairs: int
    disagreements: int
    max_calls: int
    planned_calls: int
    reused_calls: int
    calls: int
    error: Failure | None
    overlaps: list[str]
    generator_overlap: bool | None


class _Round(StrictModel):
    pair_id: str
    order: Literal["AB", "BA"]
    verdict: Verdict


class _Record(StrictModel):
    version: Literal[1]
    run_id: str
    binding: Fingerprint
    model: GeneratorID
    resolved_model: GeneratorID | None
    renderer: str | None = None
    max_calls: int = Field(ge=1)
    reused_calls: int = Field(ge=0)
    outcomes: dict[str, Outcome]
    renders: dict[str, visual.PairRenderRecord] = Field(default_factory=dict)
    rounds: list[_Round]
    error: Failure | None
    checksum: Fingerprint

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.renderer is None:
            data.pop("renderer", None)
        if not self.renders:
            data.pop("renders", None)
        return data

    def signature(self) -> str:
        data = self.model_dump(exclude={"checksum"})
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class _Checkpoint:
    """Keep the last verified prefix readable, including during a slow request."""

    def __init__(self, path: Path, plan: Experiment):
        self.path = path.expanduser().absolute()
        with open_private(self.path, plan) as reserved:
            self.previous = os.fstat(reserved.fileno())

    def save(self, record: _Record) -> None:
        record.checksum = record.signature()
        staged = NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", delete=False)
        tmp = Path(staged.name)
        try:
            with staged as file:
                file.write(record.model_dump_json(indent=2) + "\n")
                file.flush()
                os.fsync(file.fileno())
                updated = os.fstat(file.fileno())
            current = self.path.lstat()
            if (
                not os.path.samestat(current, self.previous)
                or current.st_mtime_ns != self.previous.st_mtime_ns
                or current.st_size != self.previous.st_size
            ):
                raise ValueError("Judge output changed during grading. Stopped.")
            tmp.replace(self.path)
            self.previous = updated
        finally:
            tmp.unlink(missing_ok=True)


def _criteria(pair: BlindPair) -> list[str]:
    return ([pair.expected_output] if pair.expected_output.strip() else []) + pair.criteria


def _payload(pair: BlindPair, reverse: bool) -> dict:
    a, b = pair.A.answer, pair.B.answer
    return {
        "prompt": pair.prompt,
        "files": pair.files,
        "criteria": _criteria(pair),
        "A": b if reverse else a,
        "B": a if reverse else b,
    }


def _side_visual(doc: visual.RenderedDocument) -> dict:
    return {
        "status": doc.status,
        "viewports": [c.metrics.model_dump() for c in doc.captures],
        "images": [c.png for c in doc.captures],
    }


def _visual_payload(
    pair: BlindPair,
    left: visual.RenderedDocument,
    right: visual.RenderedDocument,
    reverse: bool,
) -> dict:
    first, second = (right, left) if reverse else (left, right)
    return {
        "prompt": pair.prompt,
        "files": pair.files,
        "criteria": _criteria(pair),
        "viewports": [{"width": v.width, "height": v.height} for v in pair.viewports],
        "A": _side_visual(first),
        "B": _side_visual(second),
    }


def _identical_visual(pair: BlindPair, rec: visual.PairRenderRecord) -> bool:
    return pair.A.answer == pair.B.answer or rec.A == rec.B


def _check_side_record(pair: BlindPair, side: visual.SideRenderRecord) -> None:
    expected = [(v.width, v.height) for v in pair.viewports]
    if side.status == "rendered":
        if [(v.width, v.height) for v in side.viewports] != expected:
            raise ValueError
    elif side.viewports:
        raise ValueError


def _validate(raw: dict, payload: dict) -> Verdict:
    return validate_verdict(raw, payload["criteria"], payload["A"], payload["B"])


class Judge:
    """Derive both new requests and replay checks from the same verified experiment."""

    def __init__(self, plan: Experiment, actual: dict[Key, Trial], digest: str):
        form, self.keys = blind_form(plan, actual, digest)
        self.pairs = form.pairs
        self.plan = plan
        # Bind to the manifest and raw trials without exposing the orientation key.
        self.binding = hashlib.sha256(f"judge:v1:{digest}".encode()).hexdigest()
        self.total = len(self.pairs) * 2
        self.visual_ids = {pair.pair_id for pair in self.pairs if pair.modality == "visual"}

    def _read(self, path: Path) -> tuple[_Record, dict[Key, bool]]:
        """Rebuild the ordered prefix and check quotes or visual records offline."""
        try:
            path = path.expanduser()
            if not path.is_file():
                raise ValueError
            record = _Record.model_validate(parse_json(path.read_text(encoding="utf-8")))
            n = len(record.rounds)
            if (
                record.run_id != self.plan.id
                or record.binding != self.binding
                or record.checksum != record.signature()
                or n > self.total
                or (n == self.total) != (record.error is None)
                or bool(n) != bool(record.resolved_model)
                or record.reused_calls > n
                or record.reused_calls >= self.total
                or self.total - record.reused_calls > record.max_calls
                or not set(record.renders).issubset(self.visual_ids)
                or (bool(record.renders) and not (record.renderer and record.renderer.strip()))
            ):
                raise ValueError
            for i, row in enumerate(record.rounds):
                pair = self.pairs[i // 2]
                reverse = bool(i % 2)
                if row.pair_id != pair.pair_id or row.order != ("BA" if reverse else "AB"):
                    raise ValueError
                if pair.modality == "visual":
                    rec = record.renders.get(pair.pair_id)
                    if rec is None or not (record.renderer and record.renderer.strip()):
                        raise ValueError
                    _check_side_record(pair, rec.A)
                    _check_side_record(pair, rec.B)
                    left_rec, right_rec = (rec.B, rec.A) if reverse else (rec.A, rec.B)
                    validate_visual_verdict(
                        row.verdict.model_dump(),
                        _criteria(pair),
                        left_rec.status == "rendered",
                        right_rec.status == "rendered",
                        identical=_identical_visual(pair, rec),
                    )
                else:
                    _validate(row.verdict.model_dump(), _payload(pair, reverse))
            outcomes, marks = self._grades(record.rounds)
            if record.outcomes != outcomes:
                raise ValueError
            return record, marks
        except (OSError, ValueError, RuntimeError):
            raise ValueError("Invalid judge file or mismatch with verified experiment.") from None

    def _grades(self, rows: list[_Round]) -> tuple[dict[str, Outcome], dict[Key, bool]]:
        marks: dict[Key, bool] = {}
        outcomes: dict[str, Outcome] = dict.fromkeys(self.keys, "unfinished")
        for i in range(0, len(rows) - 1, 2):
            outcome, flags = reconcile(rows[i].verdict, rows[i + 1].verdict)
            outcomes[rows[i].pair_id] = outcome
            if flags is not None:
                a, b = self.keys[rows[i].pair_id]
                marks[a], marks[b] = flags
        return outcomes, marks

    def _summary(self, record: _Record, status: Status) -> JudgeSummary:
        counts = Counter(record.outcomes.values())
        names = {_model_key(record.model)}
        if record.resolved_model:
            names.add(_model_key(record.resolved_model))
        author = self.plan.suite.author
        generators = [
            author.cases[t.id].generator_model
            for t in self.plan.suite.tasks
            if author and t.kind == "author" and t.expect.manual
        ]
        if (gen := self.plan.suite.generation) and gen.oracle == "blind_rubric":
            for name in (gen.generator_model, gen.resolved_model):
                if name:
                    generators.append(name)
        overlap = any(_model_key(g) in names for g in generators if g)
        scored = counts["scored"]
        return JudgeSummary(
            run_id=self.plan.id,
            status=status,
            model=record.model,
            resolved_model=record.resolved_model,
            pairs=len(self.pairs),
            visual_pairs=len(self.visual_ids),
            renderer=record.renderer,
            scored_pairs=scored,
            pending_pairs=len(self.pairs) - scored,
            uncertain_pairs=counts["uncertain"],
            disagreements=counts["disagreement"],
            max_calls=record.max_calls,
            planned_calls=self.total - record.reused_calls,
            reused_calls=record.reused_calls,
            calls=len(record.rounds) - record.reused_calls + int(record.error is not None),
            error=record.error,
            overlaps=[m for m in self.plan.models if _model_key(m) in names],
            generator_overlap=overlap if overlap or all(generators) else None,
        )

    def replay(self, path: Path) -> tuple[JudgeSummary, dict[Key, bool]]:
        record, marks = self._read(path)
        summary = self._summary(record, "partial" if record.error else "complete")
        return summary, marks

    def _collect(
        self,
        record: _Record,
        timeout: int,
        checkpoint: _Checkpoint,
        rendered: dict[str, tuple[visual.RenderedDocument, visual.RenderedDocument]],
        renderer: str | None,
        progress: Callable[[int, int], None] | None,
        *,
        provider: str | None = None,
        base_url: str | None = None,
        retries: int = 0,
    ) -> Failure | None:
        """Stop on the first invalid call. Only verified rounds can be reused."""
        extra: dict[str, object] = {}
        if provider is not None:
            extra["provider"] = provider
        if base_url is not None:
            extra["base_url"] = base_url
        if retries:
            extra["retries"] = retries
        for i in range(record.reused_calls, self.total):
            pair = self.pairs[i // 2]
            reverse = bool(i % 2)
            # A hard exit during the next request must not discard paid rounds.
            record.error = "interrupted"
            checkpoint.save(record)
            if progress:
                progress(i - record.reused_calls + 1, self.total - record.reused_calls)
            if pair.modality == "visual":
                left, right = rendered[pair.pair_id]
                payload = _visual_payload(pair, left, right, reverse)
                evaluate_fn = judge_provider.evaluate_visual
            else:
                payload = _payload(pair, reverse)
                evaluate_fn = judge_provider.evaluate
            try:
                resolved, raw = evaluate_fn(record.model, payload, timeout=timeout, **extra)  # type: ignore[arg-type]
            except KeyboardInterrupt:
                return "interrupted"
            except judge_provider.RefusalError:
                return "refused"
            except (ValueError, OSError, RuntimeError):
                return "provider_error"
            if record.resolved_model is not None and resolved != record.resolved_model:
                return "model_changed"
            try:
                _MODEL.validate_python(resolved, strict=True)
                if pair.modality == "visual":
                    left, right = rendered[pair.pair_id]
                    pair_rec = record.renders.get(pair.pair_id) or visual.PairRenderRecord(
                        A=left.record(), B=right.record()
                    )
                    first, second = (right, left) if reverse else (left, right)
                    verdict = validate_visual_verdict(
                        raw,
                        payload["criteria"],
                        first.status == "rendered",
                        second.status == "rendered",
                        identical=_identical_visual(pair, pair_rec),
                    )
                    record.renders.setdefault(pair.pair_id, pair_rec)
                    if record.renderer is None:
                        record.renderer = renderer
                else:
                    verdict = _validate(raw, payload)
            except ValueError:
                return "invalid_response"
            record.rounds.append(
                _Round(pair_id=pair.pair_id, order="BA" if reverse else "AB", verdict=verdict)
            )
            record.resolved_model = resolved
            if reverse:
                record.outcomes[pair.pair_id] = reconcile(record.rounds[-2].verdict, verdict)[0]
        return None

    def run(
        self,
        model: str,
        *,
        run: bool,
        output: Path | None,
        resume: Path | None,
        max_calls: int,
        timeout: int,
        progress: Callable[[int, int], None] | None = None,
        provider: str | None = None,
        base_url: str | None = None,
        retries: int = 0,
    ) -> JudgeSummary:
        try:
            _MODEL.validate_python(model, strict=True)
        except ValueError:
            raise ValueError("Expected a valid judge model ID.") from None
        if run != (output is not None):
            raise ValueError("Use --run and --output together to authorize paid judging.")
        if resume:
            previous, _ = self._read(resume)
            if previous.model != model or previous.error is None:
                raise ValueError("Resume requires a partial file for the same judge model.")
            record = previous.model_copy(
                update={
                    "max_calls": max_calls,
                    "reused_calls": len(previous.rounds),
                    "error": None,
                }
            )
        else:
            record = _Record(
                version=1,
                run_id=self.plan.id,
                binding=self.binding,
                model=model,
                resolved_model=None,
                renderer=None,
                max_calls=max_calls,
                reused_calls=0,
                outcomes=dict.fromkeys(self.keys, "unfinished"),
                renders={},
                rounds=[],
                error=None,
                checksum="0" * 64,
            )
        remaining = self.pairs[record.reused_calls // 2 :]
        # Reversing two candidates leaves serialized size and validation unchanged.
        for pair in remaining:
            if pair.modality == "visual":
                judge_provider.validate_visual_metadata(
                    pair.prompt,
                    pair.files,
                    _criteria(pair),
                    [{"width": v.width, "height": v.height} for v in pair.viewports],
                )
            else:
                judge_provider.encode_payload(_payload(pair, False))
        if output is None:
            return self._summary(record, "plan")
        needed = self.total - record.reused_calls
        if needed > max_calls:
            raise ValueError(
                f"Judging requires {needed} requests. Increase --max-calls explicitly."
            )
        providers.check_credentials(
            model, provider=provider, base_url=base_url, purpose="blind grading"
        )
        rendered: dict[str, tuple[visual.RenderedDocument, visual.RenderedDocument]] = {}
        renderer: str | None = record.renderer
        remaining_visual = [pair for pair in remaining if pair.modality == "visual"]
        if remaining_visual:
            renderer, rendered = render_visual_pairs(remaining_visual)
            for pair in remaining_visual:
                left, right = rendered[pair.pair_id]
                if existing := record.renders.get(pair.pair_id):
                    if existing.A.status != left.status or existing.B.status != right.status:
                        raise ValueError("Visual render status changed since the partial file.")
                judge_provider.encode_visual_payload(_visual_payload(pair, left, right, False))
        checkpoint = _Checkpoint(output, self.plan)
        record.error = self._collect(
            record,
            timeout,
            checkpoint,
            rendered,
            renderer,
            progress,
            provider=provider,
            base_url=base_url,
            retries=retries,
        )
        checkpoint.save(record)
        return self._summary(record, "partial" if record.error else "complete")
