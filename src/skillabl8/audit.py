"""Local planning and bounded execution of one isolated experiment per skill."""

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from .advice import Assessment
from .agent import Agent
from .author import AuthorDraft, AuthorInfo, AuthorResult, frozen_info, inspect_author
from .benchmarks import (
    BENCHMARKS,
    BenchmarkInfo,
    BenchmarkResult,
    benchmark_info,
    plan_benchmarks,
    suggest,
    validate_benchmark,
)
from .capabilities import TrackId, classify, classify_tracks
from .decisions import Decision, Upgrade
from .engine import Experiment, Purpose, execute, preflight
from .evaluators import parse_json
from .evidence import TaskEvidence, classify_tasks
from .generate import Generated, detect_dependencies, generate
from .isolation import check_suite_location
from .policy import implicit_issue
from .sandbox import SandboxMode
from .skills import Skill, resolve_skill, scan
from .store import Store
from .suite import Generation, StrictModel, Suite, load_suite


class PlanEntry(StrictModel):
    name: str
    path: Path
    skill_sha256: str
    suite: Suite | None
    unmatched_benchmark: bool = False


class AuditPlan(StrictModel):
    version: int = Field(ge=1, le=1)
    skills: list[PlanEntry]


class Finding(StrictModel):
    name: str
    path: Path | None
    candidate_ref: str | None = None
    skill_sha256: str
    suite_sha256: str | None
    status: Literal[
        "ready",
        "needs_suite",
        "unsupported",
        "skipped",
        "preflight_passed",
        "complete",
        "incomplete",
        "not_run",
    ]
    source: str
    reason: str
    targets: int
    controls: int
    evaluators: list[str]
    dependencies: list[str] = Field(default_factory=list)
    track: TrackId | None = None
    tracks: list[TrackId] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    suggested_benchmarks: list[str] = Field(default_factory=list)
    benchmark: BenchmarkInfo | None = None
    benchmark_results: dict[str, dict[str, BenchmarkResult]] = Field(default_factory=dict)
    task_evidence: TaskEvidence | None = None
    generation: Generation | None = None
    author_evals: AuthorInfo | None = None
    author_results: dict[str, AuthorResult] = Field(default_factory=dict)
    author_generator_overlaps: list[str] = Field(default_factory=list)
    generator_overlaps: list[str] = Field(default_factory=list)
    run_id: str | None = None
    assessments: dict[str, Assessment] = Field(default_factory=dict)
    decisions: dict[str, Decision] = Field(default_factory=dict)
    upgrade: Upgrade | None = None

    @property
    def testable(self) -> bool:
        return self.suite_sha256 is not None


class AuditReport(StrictModel):
    purpose: Purpose = "audit"
    mode: Literal["plan", "dry_run", "run"]
    models: list[str]
    runs: int
    trials_per_model: int
    planned_trials: int | None
    skills: list[Finding]
    warnings: list[str]
    saved_plan: Path | None = None
    saved_suite: Path | None = None
    counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    agent_version: str | None = None

    @property
    def failed(self) -> bool:
        return self.mode != "plan" and (
            not self.trials_per_model
            or any(item.status in ("incomplete", "not_run") for item in self.skills)
        )


@dataclass
class Candidate:
    skill: Skill
    suite: Suite | None
    finding: Finding
    unmatched_benchmark: bool = False


def _candidate(
    skill: Skill,
    suite: Suite | None = None,
    *,
    skip: bool = False,
    unmatched_benchmark: bool = False,
    suite_path: Path | None = None,
    author_evals: bool = False,
    batch: bool = False,
    benchmarks: list[str] | None = None,
    allow_external: bool = False,
) -> Candidate:
    issue = implicit_issue(skill)
    deps = detect_dependencies(skill)
    generated = (
        Generated(None, "unsupported", issue)
        if issue
        else generate(skill, allow_external=allow_external)
    )
    tags = classify(skill)
    primary_track, all_tracks = classify_tracks(skill, capabilities=tags, dependencies=deps)
    if skip and unmatched_benchmark:
        # Restore the public diagnostic, never create trials for a saved empty entry.
        generated = plan_benchmarks(["auto"], tags, generated)
    elif benchmarks:
        if suite or skip:
            raise ValueError("Use --benchmark separately from --suite or --plan.")
        generated = plan_benchmarks(benchmarks, tags, generated)
        suite = generated.suite
    elif suite and suite.benchmark:
        validate_benchmark(skill, suite, allow_external=allow_external)
    draft = AuthorDraft([], {}, 0) if suite and suite.author else inspect_author(skill)
    if author_evals and not issue and (not benchmarks or suite is not None):
        if draft.tasks or not batch:
            suite = draft.attach(skill, suite)
    elif suite is None and not skip and not benchmarks:
        suite = generated.suite
    source, reason = generated.source, generated.reason
    evidence = None
    if suite is not None:
        if issue:
            raise ValueError(issue)
        author_only = bool(suite.author) and all(t.kind == "author" for t in suite.tasks)
        if source == "unsupported" and not author_only:
            raise ValueError(f"Cannot override unsupported runtime requirements for {skill.name}")
        suite.validate_workspace()
        check_suite_location(skill, suite, suite_path)
        is_blind_generated = bool(suite.generation and suite.generation.oracle == "blind_rubric")
        is_external = suite.external is not None
        if (
            not author_only
            and not suite.benchmark
            and not is_blind_generated
            and not is_external
            and {t.kind for t in suite.tasks if t.kind != "author"}
            != {
                "target",
                "control",
            }
        ):
            raise ValueError(f"Audit requires target and control tasks for {skill.name}")
        if generated.suite is None or generated.suite.sha256 != suite.sha256:
            source, reason = "manual", "Using custom tasks and checks."
        if suite.external:
            source = "external"
            reason = (
                f"Imported {suite.external.format} dataset ({suite.external.source_name}). "
                "Review task fit before running."
            )
        if suite.generation:
            if is_blind_generated:
                has_vis = any(r.modality == "visual" for r in suite.generation.rubrics.values())
                source = "generated"
                reason = (
                    "Blind-synthesized visual suite. Renders HTML locally for blind review or cross-family judging."
                    if has_vis
                    else "Blind-synthesized suite. Grade with human blind review or cross-family LLM judge."
                )
            else:
                source, reason = "generated", "Frozen suite. Review coverage before acting."
        if suite.benchmark:
            source, reason = "benchmark", "Shared public tasks. Review the fit before running."
        if suite.author:
            source = "author" if author_only else "mixed"
            reason = (
                "Author cases only. No installation or removal advice."
                if author_only
                else "Author cases are shown separately. Decisions use independent targets."
            )
            if generated.source == "unsupported":
                reason += " Response-only probe. External tools and dependencies are not validated."
        if suite.benchmark and suite.benchmark.rubrics:
            if any(r.modality == "visual" for r in suite.benchmark.rubrics.values()):
                reason += " Visual reviews render HTML locally and are descriptive only."
            else:
                reason += " Blind reviews are descriptive only."
        if suite.benchmark:
            for key in suggest(tags):
                if not BENCHMARKS[key].available:
                    reason += f" {key} excluded ({BENCHMARKS[key].evaluator} scoring unavailable)."
        evidence = classify_tasks(
            skill, suite, replay_only=source in {"examples", "mapping"}, author_inputs=draft.tasks
        )
        if source in {"examples", "mapping"}:
            reason = "Only replay cases. Add new targets with independent answers before deciding."
        if evidence.warning and (source in ("manual", "benchmark", "mixed") or evidence.duplicates):
            reason += " " + evidence.warning
        status = "ready"
    elif author_evals and not issue and not benchmarks:
        source, status, reason = "author", "skipped", "No usable author evals for this skill."
    elif source == "unsupported":
        status = "unsupported"
    elif generated.suite is not None:
        status, reason = "skipped", "Suite removed from the saved plan."
    else:
        status = "needs_suite"
    tasks = suite.tasks if suite else []
    rubrics = suite.all_rubrics if suite else {}
    eval_list = sorted({e for task in tasks for e in task.expect.evaluators})
    if any(r.modality == "visual" for r in rubrics.values()) and "visual" not in eval_list:
        eval_list = sorted([*eval_list, "visual"])
    return Candidate(
        skill,
        suite,
        Finding(
            name=skill.name,
            path=skill.path,
            skill_sha256=skill.sha256,
            suite_sha256=suite.sha256 if suite else None,
            source=source,
            task_evidence=evidence,
            generation=suite.generation if suite else None,
            author_evals=frozen_info(suite) if suite and suite.author else draft.info,
            status=status,
            reason=reason,
            dependencies=deps,
            track=primary_track,
            tracks=all_tracks,
            capabilities=tags,
            suggested_benchmarks=suggest(tags),
            benchmark=benchmark_info(suite) if suite else None,
            targets=sum(t.kind == "target" for t in tasks)
            + sum(not r.control for r in rubrics.values()),
            controls=sum(t.kind == "control" for t in tasks)
            + sum(r.control for r in rubrics.values()),
            evaluators=eval_list,
        ),
        unmatched_benchmark=suite is None and (unmatched_benchmark or benchmarks == ["auto"]),
    )


def prepare_try(
    skill: Skill,
    suite: Suite | None,
    ref: str | None,
    *,
    suite_path: Path | None = None,
    author_evals: bool = False,
    benchmarks: list[str] | None = None,
    allow_external: bool = False,
) -> Candidate:
    candidate = _candidate(
        skill,
        suite,
        suite_path=suite_path,
        author_evals=author_evals,
        benchmarks=benchmarks,
        allow_external=allow_external,
    )
    if ref is not None:
        # The downloaded directory exists only while this command is running.
        candidate.finding.path = None
        candidate.finding.candidate_ref = ref
    return candidate


def prepare(
    roots: list[Path],
    plan: Path | None,
    suite_path: Path | None = None,
    *,
    author_evals: bool = False,
    benchmarks: list[str] | None = None,
    allow_external: bool = False,
    track: TrackId | None = None,
) -> tuple[list[Candidate], list[str]]:
    if benchmarks and (plan or suite_path):
        raise ValueError("Use --benchmark separately from --suite or --plan.")
    if plan and author_evals:
        raise ValueError("A saved plan already fixes the task list. Omit --author-evals.")
    if suite_path is not None:
        if plan is not None or len(roots) != 1:
            raise ValueError("--suite requires exactly one skill directory and no --plan.")
        skill = resolve_skill(str(roots[0].expanduser()), [])
        return [
            _candidate(
                skill,
                load_suite(suite_path.expanduser()),
                suite_path=suite_path,
                author_evals=author_evals,
                allow_external=allow_external,
            )
        ], []
    if plan is None:
        skills, warnings = scan(roots)
        if track is not None:
            skills = [s for s in skills if classify_tracks(s)[0] == track]
        return [
            _candidate(
                skill,
                author_evals=author_evals,
                batch=len(skills) > 1,
                benchmarks=benchmarks,
                allow_external=allow_external,
            )
            for skill in skills
        ], warnings
    raw = plan.expanduser().read_bytes()
    try:
        parse_json(raw.decode("utf-8"))
        saved = AuditPlan.model_validate_json(raw)
    except (ValueError, RecursionError) as error:
        # A malformed plan can contain private examples. Do not print input values.
        raise ValueError("Invalid audit plan. Check version, tasks and expectations.") from error
    seen = set()
    selected = []
    for entry in saved.skills:
        if not entry.path.is_absolute() or not entry.path.is_dir():
            raise ValueError("Expected an existing absolute skill directory in the plan")
        skill = resolve_skill(str(entry.path), [])
        if skill.path in seen:
            raise ValueError("Duplicate skill directory in audit plan")
        seen.add(skill.path)
        if (skill.path, skill.name, skill.sha256) != (entry.path, entry.name, entry.skill_sha256):
            raise ValueError(f"Skill changed since planning. Regenerate the plan for {skill.path}")
        selected.append(
            _candidate(
                skill,
                entry.suite,
                skip=entry.suite is None,
                unmatched_benchmark=entry.unmatched_benchmark,
                allow_external=allow_external,
            )
        )
    return selected, []


def _outside_skills(path: Path, candidates: list[Candidate]) -> Path:
    target = path.expanduser().resolve()
    if any(target.is_relative_to(c.skill.path) for c in candidates) or any(
        (parent / "SKILL.md").is_file() for parent in (target, *target.parents)
    ):
        raise ValueError("Save plans and run storage outside skill directories")
    return target


def _write_private(path: Path, candidates: list[Candidate], data: StrictModel) -> Path:
    dest = _outside_skills(path, candidates)
    # Exclusive creation with a private mode. Never follow a dangling final symlink.
    with open(
        path.expanduser(), "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as file:
        file.write(data.model_dump_json(indent=2) + "\n")
    return dest


def save_suite(path: Path, candidate: Candidate) -> Path:
    if candidate.suite is None:
        raise ValueError("No suite available to save. Supply a reviewed --suite.")
    return _write_private(path, [candidate], candidate.suite)


def save_plan(path: Path, candidates: list[Candidate]) -> Path:
    plan = AuditPlan(
        version=1,
        skills=[
            PlanEntry(
                name=c.skill.name,
                path=c.skill.path,
                skill_sha256=c.skill.sha256,
                suite=c.suite,
                unmatched_benchmark=c.unmatched_benchmark,
            )
            for c in candidates
        ],
    )
    return _write_private(path, candidates, plan)


def summarize(
    candidates: list[Candidate],
    warnings: list[str],
    models: list[str],
    runs: int,
    *,
    run: bool,
    dry_run: bool,
    purpose: Purpose = "audit",
) -> AuditReport:
    for candidate in candidates:
        gen = candidate.finding.generation
        if candidate.suite and (author := candidate.suite.author):
            candidate.finding.author_generator_overlaps = [m for m in models if author.overlaps(m)]
        if gen:
            candidate.finding.generator_overlaps = [m for m in models if gen.overlaps(m)]
    per_model = sum(len(c.suite.tasks) for c in candidates if c.suite) * 2 * runs
    return AuditReport(
        purpose=purpose,
        mode="run" if run else "dry_run" if dry_run else "plan",
        models=Experiment.unique_models(models),
        runs=runs,
        trials_per_model=per_model,
        planned_trials=per_model * len(models) if models else None,
        skills=[c.finding for c in candidates],
        warnings=warnings,
    )


async def run_audit(
    report: AuditReport,
    candidates: list[Candidate],
    agent: Agent,
    store: Store,
    *,
    jobs: int,
    trial_timeout: int,
    retries: int = 0,
    max_tokens: int | None = None,
    sandbox: SandboxMode = "off",
    progress: Callable[[str], None] | None = None,
) -> None:
    _outside_skills(store.root, candidates)
    report.agent_version = agent.version
    ready = [c for c in candidates if c.suite is not None]
    # Check the whole batch before making the first potentially billable call.
    for candidate in ready:
        await preflight(agent, candidate.skill, candidate.suite, sandbox=sandbox)
        candidate.finding.status = "preflight_passed" if report.mode == "dry_run" else "not_run"
    if report.mode != "run":
        return
    for candidate in ready:
        item = candidate.finding
        assert candidate.suite is not None
        experiment = Experiment(
            purpose=report.purpose,
            track=item.track,
            candidate_ref=item.candidate_ref,
            skill=candidate.skill,
            suite=candidate.suite,
            suite_source=item.source,
            task_evidence=item.task_evidence,
            models=report.models,
            agent=agent.name,
            agent_version=agent.version,
            runs=report.runs,
            jobs=jobs,
            timeout=trial_timeout,
        )
        if progress is not None:
            progress(f"{item.name} · {experiment.count} trials · {experiment.id}")
        with store.record(experiment) as save:
            try:
                await execute(
                    agent,
                    experiment,
                    save,
                    retries=retries,
                    max_tokens=max_tokens,
                    sandbox=sandbox,
                )
            except ExceptionGroup as exc:
                raise RuntimeError(f"Run interrupted. Inspect run {experiment.id}") from exc
        result = store.report(experiment.id)
        item.run_id = result.id
        item.assessments = result.assessments
        item.author_results = result.author_results
        item.benchmark_results = result.benchmark_results
        item.decisions = result.decisions
        item.upgrade = result.upgrade
        item.status = result.status
        if result.status == "incomplete":
            item.reason = "Incomplete experiment. Inspect the saved run for errors."
            for other in ready:
                if other.finding.status == "not_run":
                    other.finding.reason = "Stopped after an incomplete experiment."
            break
    for model in report.models:
        counts = Counter(
            item.decisions[model].action for item in report.skills if model in item.decisions
        )
        if counts:
            report.counts[model] = dict(counts)
