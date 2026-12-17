"""Portable, versioned benchmark packs. No candidate inputs enter a factory."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from . import property_cases, qualitative
from .advice import Reads
from .author import AuthorResult
from .capabilities import CAPABILITIES, TrackId, classify, track_catalog
from .evaluators import EVALUATORS, available_routes
from .generate import Generated, _control, _csv_suite, generate
from .policy import implicit_issue
from .refactor_cases import refactor_suite
from .review_cases import review_suite
from .skills import Skill
from .suite import (
    BenchmarkManifest,
    BenchmarkRubric,
    Expectations,
    StrictModel,
    Suite,
    Task,
    Viewport,
)
from .test_design import design_suite


class BenchmarkInfo(StrictModel):
    version: int
    packs: list[str]
    checksum: str
    evaluators: list[str]
    qualitative: int
    automatic: int
    visual: int = 0


class BenchmarkResult(StrictModel):
    targets: AuthorResult
    controls: AuthorResult
    target_reads: Reads
    control_reads: Reads


def benchmark_info(suite: Suite) -> BenchmarkInfo | None:
    if not (source := suite.benchmark):
        return None
    routes = {r for t in suite.tasks if t.kind != "author" for r in available_routes(t.expect)}
    visual = sum(r.modality == "visual" for r in source.rubrics.values())
    if visual:
        routes.add("visual")
    return BenchmarkInfo(
        version=source.version,
        packs=source.packs,
        checksum=source.checksum,
        evaluators=sorted(routes),
        qualitative=len(source.rubrics),
        automatic=len(source.assignments) - len(source.rubrics),
        visual=visual,
    )


def _properties() -> Suite:
    tasks = [
        property_cases.build_property(family, 0, False)[0] for family in property_cases.FAMILIES
    ]
    return Suite(version=1, tasks=[*tasks, _control("Property test", False)])


@dataclass(frozen=True, slots=True)
class Benchmark:
    description: str
    factory: Callable[[], Suite | tuple[qualitative.Case, ...]]
    track: TrackId
    requires: tuple[str, ...] = ()
    evaluator: str | None = None
    auto_requires: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return self.evaluator is None or EVALUATORS[self.evaluator].available


# Registry order fixes composition order, independent of selector order and local skill names.
BENCHMARKS: Mapping[str, Benchmark] = MappingProxyType(
    {
        "csv": Benchmark(
            "Convert headered CSV into JSON objects with string values.",
            lambda: _csv_suite(False),
            track="knowledge",
        ),
        "property": Benchmark(
            "Choose regression properties over bounded input domains.",
            _properties,
            track="workflow",
        ),
        "test_design": Benchmark(
            "Choose inputs that expose a known regression.",
            design_suite,
            track="workflow",
        ),
        "review": Benchmark(
            "Diagnose defects in short programs.",
            review_suite,
            track="workflow",
        ),
        "refactor": Benchmark(
            "Apply a specified Python edit without unrelated changes.",
            refactor_suite,
            track="workflow",
        ),
        "writing": Benchmark(
            "Edit prose for different audiences while preserving facts.",
            qualitative.writing,
            track="prose",
            evaluator="manual",
            auto_requires=("editing",),
        ),
        "humanizing": Benchmark(
            "Remove formulaic prose without inventing details.",
            qualitative.humanizing,
            track="prose",
            requires=("writing",),
            evaluator="manual",
        ),
        "frontend": Benchmark(
            "Review page screenshots at two viewport widths.",
            qualitative.frontend,
            track="visual",
            evaluator="visual",
        ),
    }
)


def suggest(tags: list[str]) -> list[str]:
    return [
        slug
        for slug, spec in BENCHMARKS.items()
        if slug in tags and set(spec.auto_requires).issubset(tags)
    ]


def resolve(selection: list[str], tags: list[str]) -> list[str]:
    if "auto" in selection:
        if selection != ["auto"]:
            raise ValueError("Use --benchmark auto alone or name one or more packs.")
        selection = suggest(tags)
    if any(slug not in BENCHMARKS for slug in selection):
        raise ValueError("Unknown benchmark. Run 'skillabl8 benchmarks' to list packs.")
    if not set(selection).issubset(tags):
        raise ValueError("Benchmark does not match the skill's declared capabilities.")
    return _expand(selection)


def plan_benchmarks(selection: list[str], tags: list[str], draft: Generated) -> Generated:
    selected = resolve(selection, tags)
    available = [key for key in selected if BENCHMARKS[key].available]
    if selected != available:
        if selection != ["auto"]:
            raise ValueError("A selected benchmark requires unavailable visual review.")
        if not available:
            return Generated(
                None,
                "unsupported",
                "Frontend requires visual review of rendered screenshots. Briefs only.",
            )
    if draft.source == "unsupported":
        return draft
    if not available:
        return Generated(None, "needs_suite", "No compatible benchmark. Supply a reviewed --suite.")
    return Generated(
        compose(available), "benchmark", "Shared public tasks. Review the fit before running."
    )


def _expand(selection: list[str]) -> list[str]:
    selected = set(selection)
    pending = list(selection)
    while pending:
        key = pending.pop()
        if key not in BENCHMARKS:
            raise ValueError("Unknown benchmark. Run 'skillabl8 benchmarks' to list packs.")
        for dependency in BENCHMARKS[key].requires:
            if dependency not in selected:
                selected.add(dependency)
                pending.append(dependency)
    return [key for key in BENCHMARKS if key in selected]


def compose(selection: list[str]) -> Suite:
    packs = _expand(selection)
    if not packs:
        raise ValueError("No compatible benchmark. Supply a reviewed --suite.")
    tasks: list[Task] = []
    assignments: dict[str, str] = {}
    rubrics: dict[str, BenchmarkRubric] = {}
    for slug in packs:
        pack = BENCHMARKS[slug]
        if not pack.available:
            raise ValueError(
                "Frontend requires visual review of rendered screenshots. Briefs only."
            )
        source = pack.factory()
        if isinstance(source, Suite):
            cases = source.tasks
        else:
            cases = []
            for case in source:
                cases.append(
                    Task(
                        id=case.id,
                        kind="qualitative",
                        prompt=case.prompt,
                        expect=Expectations(manual=True),
                    )
                )
                rubrics[f"abl8b-{slug}-{case.id}"] = BenchmarkRubric(
                    criteria=list(case.criteria),
                    control=case.control,
                    modality=case.modality,
                    viewports=[Viewport(width=w, height=h) for w, h in case.viewports],
                )
        for task in cases:
            tid = f"abl8b-{slug}-{task.id}"
            assignments[tid] = slug
            tasks.append(task.model_copy(update={"id": tid}))
    manifest = BenchmarkManifest(
        packs=packs, assignments=assignments, rubrics=rubrics, checksum="0" * 64
    )
    manifest.checksum = manifest.signature(tasks)
    return Suite(version=1, tasks=tasks, benchmark=manifest)


def validate_benchmark(skill: Skill, suite: Suite, *, allow_external: bool = False) -> None:
    """Validate imported packs before execution. Historical reports need no current factory."""
    if not (manifest := suite.benchmark):
        return
    if issue := implicit_issue(skill):
        raise ValueError(issue)
    draft = generate(skill, allow_external=allow_external)
    if draft.source == "unsupported":
        raise ValueError(draft.reason)
    canonical = compose(resolve(manifest.packs, classify(skill)))
    if not canonical.benchmark or canonical.benchmark.checksum != manifest.checksum:
        raise ValueError("Benchmark differs from the installed public set. Review a fresh plan.")


def describe(slug: str, *, show: bool = False) -> dict:
    if slug not in BENCHMARKS:
        raise ValueError("Unknown benchmark. Run 'skillabl8 benchmarks' to list packs.")
    pack = BENCHMARKS[slug]
    source = pack.factory()
    if isinstance(source, Suite):
        rows = [t.model_dump() for t in source.tasks]
        routes = {r for task in source.tasks for r in available_routes(task.expect)}
    else:
        rows = [
            dict(
                id=c.id,
                kind="control" if c.control else "target",
                prompt=c.prompt,
                criteria=list(c.criteria),
                **(
                    {
                        "modality": c.modality,
                        "viewports": [{"width": w, "height": h} for w, h in c.viewports],
                    }
                    if c.modality == "visual"
                    else {}
                ),
            )
            for c in source
        ]
        routes = set(available_routes(Expectations(manual=True)))
        if pack.evaluator == "visual":
            routes.add("visual")
    result: dict = dict(
        id=slug,
        version=1,
        track=pack.track,
        description=pack.description,
        available=pack.available,
        requires=list(pack.requires),
        auto_requires=list(pack.auto_requires),
        evaluators=sorted(routes),
        targets=sum(t["kind"] == "target" for t in rows),
        controls=sum(t["kind"] == "control" for t in rows),
    )
    if show:
        for row in rows:
            row["id"] = f"abl8b-{slug}-{row['id']}"
        result["tasks"] = rows
    return result


def catalog() -> dict:
    return {
        "tracks": track_catalog(),
        "capabilities": {k: v.description for k, v in CAPABILITIES.items()},
        "benchmarks": [describe(slug) for slug in BENCHMARKS],
        "evaluators": {
            k: dict(description=v.description, mode=v.mode, available=v.available)
            for k, v in EVALUATORS.items()
        },
    }
