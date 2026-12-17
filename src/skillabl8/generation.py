"""Build frozen suites from bounded scenarios. A proposer never supplies the answer key."""

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Annotated, Literal, get_args

from pydantic import Field, StringConstraints, ValidationError

from . import csv_cases, property_cases, providers, scenario_provider
from .audit import Candidate, prepare_try, save_suite
from .capabilities import classify
from .generate import generate
from .policy import implicit_issue
from .skills import Skill, resolve_skill
from .suite import Expectations, Generation, StrictModel, Suite, Task
from .test_design import matches_design

type Profile = Literal["csv", "property", "test_design", "review", "refactor"]
type Word = Annotated[str, StringConstraints(pattern=r"^\p{L}{1,24}$")]
type Index = Annotated[int, Field(ge=0, lt=2**31)]


class Scenario(StrictModel):
    family: str
    variant: Index
    words: list[Word] | None = Field(default=None, min_length=2, max_length=2)
    incident: Index | None = None


class Proposal(StrictModel):
    scenarios: list[Scenario] = Field(min_length=1, max_length=48)


@dataclass(frozen=True)
class Catalog:
    profile: Profile
    families: tuple[str, ...]
    zh: bool
    curated: dict[str, Task]

    @property
    def oracle(self) -> Literal["csv_roundtrip", "bounded_property", "curated"]:
        if self.profile == "csv":
            return "csv_roundtrip"
        if self.profile == "property":
            return "bounded_property"
        return "curated"


def catalog(skill: Skill, profile: str | None = None, *, allow_external: bool = False) -> Catalog:
    if issue := implicit_issue(skill):
        raise ValueError(issue)
    if profile is not None and (
        profile not in get_args(Profile.__value__) or profile not in classify(skill)
    ):
        raise ValueError(
            "Choose a matching automatic --profile. For blind review use try --benchmark."
        )
    draft = generate(
        skill,
        independent=True,
        profile="test_design" if profile == "property" else profile,
        allow_external=allow_external,
    )
    if draft.source == "unsupported":
        raise ValueError(draft.reason)
    zh = bool(re.search(r"[\u4e00-\u9fff]", skill.description))
    if draft.source == "conversion":
        return Catalog("csv", csv_cases.FAMILIES, zh, {})
    if draft.source == "test_design" and (
        profile == "property"
        or (profile is None and matches_design(skill.description, property_only=True))
    ):
        return Catalog("property", property_cases.FAMILIES, zh, {})
    if draft.suite is not None and draft.source in ("test_design", "review", "refactor"):
        curated = {t.id: t for t in draft.suite.tasks if t.kind == "target"}
        return Catalog(draft.source, tuple(curated), zh, curated)
    raise ValueError(
        "No independent answer source for this skill. Supply a reviewed --suite with "
        "independently checked answers. Documented examples alone are replays."
    )


def _brief(catalog: Catalog, count: int, seed: int) -> str:
    # Deliberately accept no path, skill body, example, answer, or user prompt here.
    if catalog.profile == "csv":
        scope = (
            "CSV to JSON arrays of string-valued objects with original headers. For each "
            "scenario propose two different concrete nouns as data, 1-24 letters each. "
            "Cover different scripts, case, and lengths. Choose confusingly similar values "
            "for rows and plausible column names as data for headers. "
            'Example shape: {"family":"comma","variant":11,"words":["olive","plum"]}.'
        )
    else:
        scope = (
            "Selecting regression properties. Vary incident index among failing inputs "
            "(zero based, wraps). Variant changes block size, divisor, alphabet, time cycle "
            "or upper bound. The generated parameter is (seed + variant) modulo 2^31. "
            "Pagination uses 10 + parameter % 17 records per page, split has 3 + parameter % 8 "
            "people, clock has 24 - parameter % 11 ticks, intervals end at 5 + parameter % 6, "
            "version-order compares minor versions up to 15 + parameter % 18. "
            "Cover small boundaries, near misses, and typical incidents. "
            'Example shape: {"family":"pagination","variant":7,"incident":10}.'
        )
    return (
        f"Design {count} test scenarios. {scope} Families: {', '.join(catalog.families)}. "
        "Use distinct families until all are covered. Balance the families to within one. "
        "Use distinct (family, variant) pairs. All numbers are integers from 0 to 2147483647. "
        f"Variation seed {seed}. Return only a JSON object with one key, scenarios, an array "
        "of exactly the requested objects. No answers, prompts, code or extra fields."
    )


def _validate_proposal(raw: dict, catalog: Catalog, count: int) -> list[Scenario]:
    try:
        items = Proposal.model_validate(raw).scenarios
    except ValidationError:
        raise ValueError(
            "Invalid scenario proposal. Check the expected fields and data types."
        ) from None
    counts = Counter(item.family for item in items)
    if (
        len(items) != count
        or len({(s.family, s.variant) for s in items}) != count
        or not counts.keys() <= set(catalog.families)
        or any(
            abs(counts[f] * len(catalog.families) - count) >= len(catalog.families)
            for f in catalog.families
        )
    ):
        raise ValueError("Expected distinct, balanced scenarios from the requested families.")
    required = {"family", "variant", "words" if catalog.profile == "csv" else "incident"}
    for s in items:
        if s.model_fields_set != required or (
            s.words is None if catalog.profile == "csv" else s.incident is None
        ):
            raise ValueError("Missing or unexpected parameters for this scenario profile.")
    return items


def _controls(cat: Catalog, seed: int) -> list[Task]:
    rng = Random(f"controls:{seed}")
    number, total = rng.randrange(1000, 9999), rng.randrange(8, 30)
    label = {
        "csv": "CSV → JSON",
        "property": "Property test",
        "review": "Code review",
        "refactor": "Refactor",
        "test_design": "Regression test",
    }[cat.profile]
    extract = "仅返回这条记录的工单号。" if cat.zh else "Return only the ticket ID in this note."
    count = "只返回已完成的数量。" if cat.zh else "Return only the number completed."
    return [
        Task(
            id="abl8g-control-id",
            kind="control",
            prompt=f"{extract}\n[TKT-{number}] {label}",
            expect=Expectations(answer=f"TKT-{number}"),
        ),
        Task(
            id="abl8g-control-count",
            kind="control",
            prompt=f"{count}\n{label} · "
            + (f"已完成 {total}，等待 3" if cat.zh else f"completed {total}, pending 3"),
            expect=Expectations(answer=str(total)),
        ),
    ]


def _check_grader(task: Task) -> None:
    expected = task.expect
    correct = expected.answer or expected.python_ast or json.dumps(expected.json_equals)
    if not all(expected.grade(correct, {}).values()) or all(expected.grade("[]", {}).values()):
        raise ValueError("A reference or negative grader check failed.")


def build(
    skill: Skill,
    cat: Catalog,
    count: int,
    seed: int,
    generator: str | None,
    timeout: int,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    allow_external: bool = False,
) -> Candidate:
    resolved = None
    if generator:
        providers.check_credentials(
            generator,
            provider=provider,
            base_url=base_url,
            purpose="model-assisted generation",
        )
        propose_extra: dict[str, object] = {}
        if provider is not None:
            propose_extra["provider"] = provider
        if base_url is not None:
            propose_extra["base_url"] = base_url
        if retries:
            propose_extra["retries"] = retries
        resolved, raw = scenario_provider.propose(
            generator,
            _brief(cat, count, seed),
            timeout=timeout,
            **propose_extra,  # type: ignore[arg-type]
        )
        scenarios = _validate_proposal(raw, cat, count)
    else:
        families = list(cat.families)
        if seed:
            Random(seed).shuffle(families)
        scenarios = [
            Scenario(family=families[i % len(families)], variant=i // len(families))
            for i in range(count)
        ]

    tasks: list[Task] = []
    mapping: dict[str, str] = {}
    exercises: set[str] = set()
    checked = faulty = 0
    for i, item in enumerate(scenarios):
        family = item.family
        variant = (seed + item.variant) % 2**31
        if cat.profile == "csv":
            task = csv_cases.build_csv(family, variant, cat.zh, words=item.words)
            checked += 1
            faulty += 1
        elif cat.profile == "property":
            task, inputs, defects = property_cases.build_property(
                family, variant, cat.zh, incident=item.incident
            )
            # Reshuffling options does not make a new specification or incident.
            exercise = task.prompt.partition("\nA. ")[0]
            if exercise in exercises:
                raise ValueError("Duplicate property exercise. Try a fresh seed or proposal.")
            exercises.add(exercise)
            checked += inputs
            faulty += defects
        else:
            task = cat.curated[family]
        new_id = f"abl8g-{i + 1}-{family}"
        tasks.append(task.model_copy(update={"id": new_id}))
        mapping[new_id] = family
    tasks.extend(_controls(cat, seed))
    for task in tasks:
        _check_grader(task)
    meta = Generation(
        profile=cat.profile,
        oracle=cat.oracle,
        families=mapping,
        seed=seed,
        skill_sha256=skill.sha256,
        generator_model=generator,
        resolved_model=resolved,
        checked_inputs=checked,
        faulty_outputs=faulty,
        checksum="0" * 64,
    )
    meta.checksum = meta.signature(tasks)
    suite = Suite(version=1, tasks=tasks, generation=meta)
    if resolve_skill(str(skill.path), []) != skill:
        raise ValueError("The skill changed during generation. Retry with the intended package.")
    candidate = prepare_try(skill, suite, None, allow_external=allow_external)
    evidence = candidate.finding.task_evidence
    if not evidence or evidence.warning:
        raise ValueError(
            "Failed independence checks. Remove duplicates or replays and try a fresh seed."
        )
    return candidate


def _destination(path: Path, skill: Skill) -> Path:
    path = path.expanduser()
    if path.is_symlink():
        raise ValueError("Refusing a symlink output.")
    if path.is_dir() or not path.suffix:
        path = path / "suite.json"
    dest = path.resolve()
    if path.exists() or path.is_symlink():
        raise ValueError("Output already exists. Choose a new file.")
    if dest.is_relative_to(skill.path) or any((p / "SKILL.md").is_file() for p in dest.parents):
        raise ValueError("Save the generated suite outside all skill directories.")
    if dest.name.casefold() == "skill.md":
        raise ValueError("Choose a suite filename other than SKILL.md.")
    return dest


def generate_suite(
    skill: Skill,
    *,
    profile: str | None = None,
    output: Path | None,
    cases: int | None,
    seed: int,
    generator: str | None,
    run: bool,
    timeout: int,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    allow_external: bool = False,
) -> dict:
    if run and (not generator or not output):
        raise ValueError("Model generation requires --generator MODEL and --output FILE.")
    if generator is not None and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", generator):
        raise ValueError("Invalid generator model ID.")
    cat = catalog(skill, profile, allow_external=allow_external)
    count = cases - 2 if cases is not None else len(cat.families)
    if cat.curated and (generator or count > len(cat.families)):
        raise ValueError(
            f"Curated {cat.profile} cases are offline only. Select at most {len(cat.families) + 2} cases."
        )
    dest = _destination(output, skill) if output else None
    summary = dict(
        skill=skill.name,
        skill_sha256=skill.sha256,
        profile=cat.profile,
        seed=seed,
        targets=count,
        controls=2,
        families=min(count, len(cat.families)),
        generator_model=generator,
        oracle=cat.oracle,
    )
    if generator and not run:
        return dict(**summary, mode="plan", output=None, model_called=False)
    candidate = build(
        skill,
        cat,
        count,
        seed,
        generator,
        timeout,
        provider=provider,
        base_url=base_url,
        retries=retries,
        allow_external=allow_external,
    )
    meta = candidate.finding.generation
    assert meta is not None
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        save_suite(dest, candidate)
    return dict(
        **summary,
        mode="saved" if dest else "preview",
        model_called=bool(generator),
        resolved_model=meta.resolved_model,
        output=str(dest) if dest else None,
        suite_sha256=candidate.finding.suite_sha256,
        checked_inputs=meta.checked_inputs,
        faulty_outputs=meta.faulty_outputs,
    )
