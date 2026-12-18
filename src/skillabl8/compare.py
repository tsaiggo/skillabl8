"""Skill iteration comparison (v1 -> v2) with shared-baseline 3-arm execution and offline diffing."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from random import Random
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from .advice import OVERLAP_NOTE, Confidence, EvidenceBasis, Reads
from .agent import Agent
from .analysis import Pair, analyze
from .author import inspect_author
from .author_review import Key, read_review
from .benchmarks import compose, resolve, validate_benchmark
from .capabilities import classify, classify_tracks
from .decisions import Action, decide
from .engine import Experiment, Trial, _trial, preflight
from .evidence import classify_tasks
from .generate import generate
from .isolation import check_suite_location
from .judge import Judge
from .policy import implicit_issue
from .sandbox import SandboxMode, require_sandbox
from .skills import Skill
from .store import Report, Store
from .suite import Suite

type CompareAction = Literal["ship_v2", "keep_v1", "retire_both", "review"]
type TaskDirection = Literal["improved", "regressed", "unchanged", "incomplete"]


class TaskTransition(BaseModel):
    task_id: str
    kind: Literal["target", "control"]
    baseline_v1_rate: float | None
    baseline_v2_rate: float | None
    v1_rate: float | None
    v2_rate: float | None
    delta_v2_vs_v1: float | None
    direction: TaskDirection


class ModelComparison(BaseModel):
    model: str
    action: CompareAction
    confidence: Confidence = "low"
    evidence_basis: EvidenceBasis = "objective"
    reason: str
    v1_action: Action | None = None
    v2_action: Action | None = None
    baseline_rate: float | None = None
    v1_rate: float | None = None
    v2_rate: float | None = None
    v1_lift: float | None = None
    v2_lift: float | None = None
    lift_change: float | None = None
    v2_vs_v1_delta: float | None = None
    v2_vs_v1_p_value: float | None = None
    improved_tasks: list[str] = Field(default_factory=list)
    regressed_tasks: list[str] = Field(default_factory=list)
    unchanged_tasks: list[str] = Field(default_factory=list)
    control_regressions: list[str] = Field(default_factory=list)
    v1_reads: Reads = Field(default_factory=Reads)
    v2_reads: Reads = Field(default_factory=Reads)
    read_rate_v1: float | None = None
    read_rate_v2: float | None = None
    tokens_v1: float | None = None
    tokens_v2: float | None = None
    tokens_delta_v2_vs_v1: float | None = None
    latency_ms_v1: float | None = None
    latency_ms_v2: float | None = None
    latency_delta_ms_v2_vs_v1: float | None = None
    shared_baseline: bool = False
    tasks: list[TaskTransition] = Field(default_factory=list)


class CompareReport(BaseModel):
    v1_skill: str
    v2_skill: str
    v1_sha256: str
    v2_sha256: str
    v1_run_id: str
    v2_run_id: str
    suite_sha256: str
    agent: str
    models: list[str]
    shared_baseline: bool
    identical_skills: bool
    status: Literal["complete", "incomplete"]
    warnings: list[str] = Field(default_factory=list)
    comparisons: dict[str, ModelComparison] = Field(default_factory=dict)


def resolve_compare_suite(
    v1: Skill,
    v2: Skill,
    *,
    suite: Suite | None = None,
    suite_path: Path | None = None,
    benchmarks: list[str] | None = None,
    allow_external: bool = False,
) -> tuple[Suite, list[str]]:
    """Validate v1 and v2 on one shared suite without requiring models yet."""
    if suite is not None and benchmarks:
        raise ValueError("Use either --suite FILE or --benchmark PACK, not both.")
    for label, skill in (("v1", v1), ("v2", v2)):
        if issue := implicit_issue(skill):
            raise ValueError(f"{label}: {issue}")
        draft = generate(skill, allow_external=allow_external)
        if draft.source == "unsupported":
            raise ValueError(f"{label}: {draft.reason}")

    if suite is None:
        if benchmarks:
            tags_v1 = classify(v1)
            tags_v2 = classify(v2)
            selected_v2 = resolve(benchmarks, tags_v2)
            if benchmarks == ["auto"]:
                shared_tags = [t for t in tags_v2 if t in set(tags_v1)]
                selected = resolve(["auto"], shared_tags) if shared_tags else selected_v2
            else:
                selected = selected_v2
            suite = compose(selected)
        else:
            raise ValueError("Provide --suite FILE or --benchmark PACK to compare v1 and v2.")

    suite.validate_workspace()
    for skill in (v1, v2):
        check_suite_location(skill, suite, suite_path)
        if suite.benchmark:
            validate_benchmark(skill, suite, allow_external=allow_external)

    bound_sha = (
        suite.generation.skill_sha256
        if suite.generation
        else (suite.author.skill_sha256 if suite.author else None)
    )
    if bound_sha is not None and bound_sha not in {v1.sha256, v2.sha256}:
        raise ValueError("Frozen suite hash matches neither v1 nor v2. Regenerate for one of them.")

    warnings: list[str] = []
    if v1.sha256 == v2.sha256:
        warnings.append("v1 and v2 have identical skill SHA-256 fingerprints.")
    return suite, warnings


def prepare_compare_plans(
    v1: Skill,
    v2: Skill,
    *,
    suite: Suite | None = None,
    suite_path: Path | None = None,
    benchmarks: list[str] | None = None,
    models: list[str],
    agent_name: str,
    agent_version: str,
    runs: int = 1,
    timeout: int = 180,
    jobs: int = 1,
    allow_external: bool = False,
) -> tuple[Experiment, Experiment, list[str]]:
    """Validate v1 and v2 on one shared suite and construct paired Experiment plans."""
    resolved_suite, warnings = resolve_compare_suite(
        v1,
        v2,
        suite=suite,
        suite_path=suite_path,
        benchmarks=benchmarks,
        allow_external=allow_external,
    )
    bound_sha = (
        resolved_suite.generation.skill_sha256
        if resolved_suite.generation
        else (resolved_suite.author.skill_sha256 if resolved_suite.author else None)
    )
    ev1 = classify_tasks(
        v1,
        resolved_suite,
        author_inputs=None if resolved_suite.author else inspect_author(v1).tasks,
        allow_skill_sha_mismatch=bound_sha is not None,
    )
    ev2 = classify_tasks(
        v2,
        resolved_suite,
        author_inputs=None if resolved_suite.author else inspect_author(v2).tasks,
        allow_skill_sha_mismatch=bound_sha is not None,
    )
    source = (
        ("mixed" if any(t.kind != "author" for t in resolved_suite.tasks) else "author")
        if resolved_suite.author
        else (
            "generated"
            if resolved_suite.generation
            else "benchmark"
            if resolved_suite.benchmark
            else "external"
            if resolved_suite.external
            else "manual"
        )
    )
    Experiment.unique_models(models)
    primary_track, _ = classify_tracks(v2)
    p1 = Experiment(
        purpose="audit",
        track=primary_track,
        skill=v1,
        suite=resolved_suite,
        suite_source=source,
        task_evidence=ev1,
        agent=agent_name,
        agent_version=agent_version,
        models=list(models),
        runs=runs,
        timeout=timeout,
        jobs=jobs,
    )
    p2 = Experiment(
        purpose="audit",
        track=primary_track,
        skill=v2,
        suite=resolved_suite,
        suite_source=source,
        task_evidence=ev2,
        agent=agent_name,
        agent_version=agent_version,
        models=list(models),
        runs=runs,
        timeout=timeout,
        jobs=jobs,
    )
    return p1, p2, warnings


async def preflight_compare(
    agent: Agent, v1: Skill, v2: Skill, suite: Suite, *, sandbox: SandboxMode = "off"
) -> None:
    """Verify isolation for baseline, v1, and v2 before any potentially billable execution."""
    await preflight(agent, v1, suite, sandbox=sandbox)
    await preflight(agent, v2, suite, sandbox=sandbox)


async def execute_compare(
    agent: Agent,
    v1_plan: Experiment,
    v2_plan: Experiment,
    store: Store,
    *,
    retries: int = 0,
    max_tokens: int | None = None,
    sandbox: SandboxMode = "off",
    progress: Callable[[str], None] | None = None,
) -> None:
    """Run randomized 3-arm [baseline, v1, v2] triplets, sharing baseline trials across both runs."""
    if retries < 0 or retries > 5:
        raise ValueError("Retries must be between 0 and 5.")
    if max_tokens is not None and max_tokens < 1:
        raise ValueError("Token budget (--max-tokens) must be at least 1.")
    require_sandbox(v1_plan.suite, sandbox)
    if (
        v1_plan.suite.sha256 != v2_plan.suite.sha256
        or v1_plan.models != v2_plan.models
        or v1_plan.runs != v2_plan.runs
    ):
        raise ValueError("v1 and v2 comparison plans must share the same suite, models, and runs.")
    if store.root.is_relative_to(v1_plan.skill.path) or store.root.is_relative_to(
        v2_plan.skill.path
    ):
        raise ValueError("Run storage must be outside both source skill directories.")

    triplets = list(v1_plan.pairs())
    rng = Random(f"{v1_plan.id}:{v2_plan.id}")
    iterator = iter(triplets)
    stopped_models: set[str] = set()
    isolation_failed = False
    budget_exhausted = False
    spent_tokens = 0
    done_triplets = 0

    with store.record(v1_plan) as save_v1, store.record(v2_plan) as save_v2:

        async def worker() -> None:
            nonlocal isolation_failed, budget_exhausted, spent_tokens, done_triplets
            for model, task, repeat in iterator:
                if isolation_failed or budget_exhausted:
                    return
                if model in stopped_models:
                    continue
                if max_tokens is not None and spent_tokens >= max_tokens:
                    budget_exhausted = True
                    return
                arms: list[Literal["baseline", "v1", "v2"]] = ["baseline", "v1", "v2"]
                rng.shuffle(arms)
                for slot in arms:
                    if isolation_failed or model in stopped_models:
                        break
                    if slot == "baseline":
                        trial = await _trial(
                            agent,
                            v1_plan,
                            model,
                            task,
                            repeat,
                            "baseline",
                            retries=retries,
                            sandbox=sandbox,
                        )
                        save_v1(trial)
                        save_v2(trial)
                    elif slot == "v1":
                        trial = await _trial(
                            agent,
                            v1_plan,
                            model,
                            task,
                            repeat,
                            "enabled",
                            retries=retries,
                            sandbox=sandbox,
                        )
                        save_v1(trial)
                    else:
                        trial = await _trial(
                            agent,
                            v2_plan,
                            model,
                            task,
                            repeat,
                            "enabled",
                            retries=retries,
                            sandbox=sandbox,
                        )
                        save_v2(trial)
                    spent_tokens += (trial.input_tokens or 0) + (trial.output_tokens or 0)
                    if trial.error is not None:
                        stopped_models.add(model)
                        if trial.visible is None:
                            isolation_failed = True
                done_triplets += 1
                if progress is not None:
                    progress(
                        f"Compare · {done_triplets}/{len(triplets)} triplets · {model} · {task.id}"
                    )

        async with asyncio.TaskGroup() as group:
            workers = max(1, min(v1_plan.jobs, len(triplets)))
            for _ in range(workers):
                group.create_task(worker())


def _diff(before: float | None, after: float | None) -> float | None:
    return None if before is None or after is None else after - before


def _rate(values: list[bool]) -> float | None:
    return mean(values) if values else None


def _read_rate(reads: Reads) -> float | None:
    total = reads.verified + reads.partial + reads.not_observed + reads.unknown
    return (reads.verified / total) if total else None


def _task_roles(suite: Suite) -> dict[str, Literal["target", "control"]]:
    roles: dict[str, Literal["target", "control"]] = {}
    rubrics = suite.all_rubrics
    for task in suite.tasks:
        if task.kind in ("target", "control"):
            roles[task.id] = task.kind
        elif task.kind == "qualitative" and task.id in rubrics:
            roles[task.id] = "control" if rubrics[task.id].control else "target"
    return roles


def _load_grades(
    plan: Experiment,
    actual: dict[Key, Trial],
    checksum: str | None,
    *,
    review_path: Path | None,
    judge_path: Path | None,
) -> dict[Key, bool]:
    if review_path is None and judge_path is None:
        return {}
    if checksum is None:
        raise ValueError("Blind grading requires complete, finalized runs.")
    if review_path is not None and judge_path is not None:
        raise ValueError("Supply either a review sheet or a judge file per run, not both.")
    if review_path is not None:
        return read_review(review_path, plan, actual, checksum)
    assert judge_path is not None
    _, grades = Judge(plan, actual, checksum).replay(judge_path)
    return grades


def _trial_passed(
    actual: dict[Key, Trial], key: Key, manual: bool, grades: dict[Key, bool]
) -> bool | None:
    trial = actual.get(key)
    if trial is None or trial.error is not None:
        return None
    if manual:
        return grades.get(key)
    return trial.passed


def _shared_baseline(
    v1_actual: dict[Key, Trial],
    v2_actual: dict[Key, Trial],
    models: list[str],
    suite: Suite,
    runs: int,
) -> bool:
    checked = 0
    for model in models:
        for task in suite.tasks:
            for rep in range(1, runs + 1):
                k: Key = (model, task.id, rep, "baseline")
                a, b = v1_actual.get(k), v2_actual.get(k)
                if a is None or b is None:
                    continue
                checked += 1
                if (a.answer, a.passed, a.elapsed_ms, a.error) != (
                    b.answer,
                    b.passed,
                    b.elapsed_ms,
                    b.error,
                ):
                    return False
    return checked > 0


def _compare_model(
    model: str,
    *,
    v1_plan: Experiment,
    v2_plan: Experiment,
    v1_report: Report,
    v2_report: Report,
    v1_actual: dict[Key, Trial],
    v2_actual: dict[Key, Trial],
    v1_grades: dict[Key, bool],
    v2_grades: dict[Key, bool],
    shared_base: bool,
) -> ModelComparison:
    suite = v2_plan.suite
    roles = _task_roles(suite)
    task_map = {t.id: t for t in suite.tasks}
    replayed = set(v2_plan.task_evidence.replayed) if v2_plan.task_evidence else set()
    if v1_plan.task_evidence:
        replayed |= set(v1_plan.task_evidence.replayed)

    v1_assess = v1_report.assessments[model]
    v2_assess = v2_report.assessments[model]
    v1_metrics = v1_report.metrics[model]
    v2_metrics = v2_report.metrics[model]
    v1_complete = v1_report.status == "complete" and not v1_report.summaries[model].incomplete_pairs
    v2_complete = v2_report.status == "complete" and not v2_report.summaries[model].incomplete_pairs
    both_complete = v1_complete and v2_complete

    v1_dec = (
        v1_report.decisions.get(model)
        if v1_report.decisions
        else (
            decide("audit", v1_assess, v1_metrics, complete=v1_complete)
            if v1_plan.agent != "demo"
            else None
        )
    )
    v2_dec = (
        v2_report.decisions.get(model)
        if v2_report.decisions
        else (
            decide("audit", v2_assess, v2_metrics, complete=v2_complete)
            if v2_plan.agent != "demo"
            else None
        )
    )

    transitions: list[TaskTransition] = []
    target_compare_pairs: list[Pair] = []
    improved: list[str] = []
    regressed: list[str] = []
    unchanged: list[str] = []
    control_regressions: list[str] = []
    v2_unverified_changed: list[str] = []

    runs_common = min(v1_plan.runs, v2_plan.runs)
    per_task_v1_enabled: dict[str, list[bool]] = defaultdict(list)
    per_task_v2_enabled: dict[str, list[bool]] = defaultdict(list)

    for task_id, kind in roles.items():
        manual = task_map[task_id].expect.manual
        b1_vals: list[bool] = []
        b2_vals: list[bool] = []
        e1_vals: list[bool] = []
        e2_vals: list[bool] = []
        for rep in range(1, v1_plan.runs + 1):
            b1 = _trial_passed(v1_actual, (model, task_id, rep, "baseline"), manual, v1_grades)
            e1 = _trial_passed(v1_actual, (model, task_id, rep, "enabled"), manual, v1_grades)
            if b1 is not None and e1 is not None:
                b1_vals.append(b1)
                e1_vals.append(e1)
                per_task_v1_enabled[task_id].append(e1)
        for rep in range(1, v2_plan.runs + 1):
            b2 = _trial_passed(v2_actual, (model, task_id, rep, "baseline"), manual, v2_grades)
            e2 = _trial_passed(v2_actual, (model, task_id, rep, "enabled"), manual, v2_grades)
            if b2 is not None and e2 is not None:
                b2_vals.append(b2)
                e2_vals.append(e2)
                per_task_v2_enabled[task_id].append(e2)

        b1_rate, b2_rate = _rate(b1_vals), _rate(b2_vals)
        e1_rate, e2_rate = _rate(e1_vals), _rate(e2_vals)
        delta = _diff(e1_rate, e2_rate)
        direction: TaskDirection
        if delta is None:
            direction = "incomplete"
        elif delta > 0:
            direction = "improved"
        elif delta < 0:
            direction = "regressed"
        else:
            direction = "unchanged"

        transitions.append(
            TaskTransition(
                task_id=task_id,
                kind=kind,
                baseline_v1_rate=b1_rate,
                baseline_v2_rate=b2_rate,
                v1_rate=e1_rate,
                v2_rate=e2_rate,
                delta_v2_vs_v1=delta,
                direction=direction,
            )
        )

        if kind == "control":
            if (b2_rate is not None and e2_rate is not None and e2_rate < b2_rate) or (
                delta is not None and delta < 0
            ):
                control_regressions.append(task_id)
            continue

        if task_id in replayed:
            continue
        if direction == "improved":
            improved.append(task_id)
        elif direction == "regressed":
            regressed.append(task_id)
        elif direction == "unchanged":
            unchanged.append(task_id)

        if direction in ("improved", "regressed"):
            # Require verified v2 reads on tasks whose outcome changed vs v1.
            for rep in range(1, v2_plan.runs + 1):
                t2 = v2_actual.get((model, task_id, rep, "enabled"))
                if t2 is None or t2.skill_read != "verified":
                    v2_unverified_changed.append(task_id)
                    break

        for rep in range(1, runs_common + 1):
            p1 = _trial_passed(v1_actual, (model, task_id, rep, "enabled"), manual, v1_grades)
            p2 = _trial_passed(v2_actual, (model, task_id, rep, "enabled"), manual, v2_grades)
            target_compare_pairs.append(Pair(task_id=task_id, repeat=rep, baseline=p1, enabled=p2))

    # Apply scenario-family grouping when the suite is grouped.
    eval_pairs = target_compare_pairs
    if suite.generation and suite.generation.grouped:
        eval_pairs = [
            p.model_copy(update={"task_id": suite.generation.families[p.task_id], "repeat": i})
            for i, p in enumerate(target_compare_pairs)
            if p.task_id in suite.generation.families
        ]
    diff_summary = analyze(eval_pairs)

    t1 = v1_assess.decision_targets or v1_assess.targets
    t2 = v2_assess.decision_targets or v2_assess.targets
    r1 = v1_assess.decision_reads or v1_assess.target_reads
    r2 = v2_assess.decision_reads or v2_assess.target_reads
    rr1, rr2 = _read_rate(r1), _read_rate(r2)
    base_rate = t2.baseline_rate if t2.baseline_rate is not None else t1.baseline_rate
    v1_rate = t1.enabled_rate
    v2_rate = t2.enabled_rate
    v1_lift = t1.delta
    v2_lift = t2.delta
    lift_change = _diff(v1_lift, v2_lift)
    v2_vs_v1_delta = (
        diff_summary.delta if diff_summary.delta is not None else _diff(v1_rate, v2_rate)
    )

    tokens_v1 = v1_metrics["enabled"].tokens
    tokens_v2 = v2_metrics["enabled"].tokens
    tokens_delta = _diff(tokens_v1, tokens_v2)
    lat_v1 = v1_metrics["enabled"].elapsed_ms
    lat_v2 = v2_metrics["enabled"].elapsed_ms
    lat_delta = _diff(lat_v1, lat_v2)

    evidence_basis: EvidenceBasis = v2_assess.evidence_basis
    if v1_assess.evidence_basis != v2_assess.evidence_basis:
        evidence_basis = "none"

    action: CompareAction = "review"
    confidence: Confidence = "low"
    reason = "No statistically decisive difference between v1 and v2."

    is_synthetic = v1_plan.agent == "demo" or v2_plan.agent == "demo"
    has_overlap = v1_assess.generator_overlap or v2_assess.generator_overlap
    judge_blocked = bool(
        (
            v1_report.judge
            and (model in v1_report.judge.overlaps or v1_report.judge.generator_overlap)
        )
        or (
            v2_report.judge
            and (model in v2_report.judge.overlaps or v2_report.judge.generator_overlap)
        )
    )
    author_only = v1_report.suite_source == "author" or v2_report.suite_source == "author"
    blind_ungraded = not roles or (
        any(task_map[tid].expect.manual for tid in roles) and diff_summary.complete_pairs == 0
    )

    if is_synthetic:
        reason = "Synthetic demo runs cannot support a shipping recommendation."
    elif not both_complete or diff_summary.incomplete_pairs:
        reason = "One or both runs are incomplete. Repeat missing trials before deciding."
    elif author_only:
        reason = "Author-only cases are descriptive only. Add independent tasks before deciding."
    elif blind_ungraded:
        reason = "Blind-rubric runs require --review-v1/--review-v2 or --judge-v1/--judge-v2 before deciding."
    elif has_overlap or judge_blocked:
        reason = OVERLAP_NOTE
    elif v1_dec and v2_dec and v1_dec.action == "retire" and v2_dec.action == "retire":
        action = "retire_both"
        confidence = v2_dec.confidence
        reason = (
            "Baseline already solves these tasks natively on both v1 and v2 with verified reads. "
            "Likely internalized; neither version is needed on this model."
        )
    elif v2_unverified_changed:
        drop_note = (
            f" Verified read rate dropped from {rr1:.0%} to {rr2:.0%}."
            if rr1 is not None and rr2 is not None and rr2 < rr1
            else ""
        )
        reason = f"Some v1->v2 outcome changes lack verified v2 skill reads.{drop_note} Inspect triggering."
    else:
        is_blind = evidence_basis in ("human_review", "llm_judge")
        tier: Confidence = ("medium" if diff_summary.tasks >= 6 else "low") if is_blind else "high"
        gain = diff_summary.verdict == "beneficial" or (
            is_blind
            and diff_summary.task_wins >= 3
            and diff_summary.task_losses == 0
            and (diff_summary.delta or 0.0) >= 0.5
        )
        loss = diff_summary.verdict == "harmful" or (
            is_blind
            and diff_summary.task_losses >= 3
            and diff_summary.task_wins == 0
            and (diff_summary.delta or 0.0) <= -0.5
        )
        if loss or (v1_dec and v2_dec and v1_dec.action == "keep" and v2_dec.action == "remove"):
            action = "keep_v1"
            confidence = tier
            reason = "v2 regressed relative to v1 or became harmful against baseline. Keep v1."
        elif control_regressions:
            reason = (
                f"v2 regressed {len(control_regressions)} control task(s) "
                f"({', '.join(control_regressions[:3])}). Fix side effects before shipping."
            )
        elif (gain and (not v2_dec or v2_dec.action != "remove") and not regressed) or (
            v1_dec and v2_dec and v1_dec.action == "remove" and v2_dec.action == "keep"
        ):
            action = "ship_v2"
            confidence = tier
            reason = (
                "v2 significantly outperformed v1 with verified reads and zero control regressions."
                if gain
                else "v2 eliminated v1's regression and now improves over baseline with verified reads."
            )
        elif gain and regressed:
            reason = "v2 improved overall but regressed on some tasks. Review regressions before shipping."
        elif rr1 is not None and rr2 is not None and rr2 < rr1 - 0.1:
            reason = (
                f"No decisive quality change, and v2 verified read rate dropped "
                f"({rr1:.0%} -> {rr2:.0%}). Check SKILL.md description."
            )
        elif (
            v2_vs_v1_delta == 0.0
            and tokens_delta is not None
            and tokens_v1
            and tokens_delta / tokens_v1 <= -0.15
        ):
            pct = abs(tokens_delta / tokens_v1)
            reason = (
                f"Quality tied between v1 and v2, with ~{pct:.0%} lower token usage on v2. "
                "Consider shipping v2 after spot-checking outputs."
            )
        elif v2_dec and v2_dec.action == "remove":
            reason = "v2 underperforms the no-skill baseline. Do not ship."
        elif diff_summary.task_wins or diff_summary.task_losses:
            reason = (
                f"Mixed or underpowered v1->v2 signal "
                f"({len(improved)} improved, {len(regressed)} regressed, p={diff_summary.p_value:.3g})."
                if diff_summary.p_value is not None
                else f"Mixed v1->v2 signal ({len(improved)} improved, {len(regressed)} regressed)."
            )
        else:
            reason = "v1 and v2 tied on every evaluated target task."

    return ModelComparison(
        model=model,
        action=action,
        confidence=confidence,
        evidence_basis=evidence_basis,
        reason=reason,
        v1_action=v1_dec.action if v1_dec else None,
        v2_action=v2_dec.action if v2_dec else None,
        baseline_rate=base_rate,
        v1_rate=v1_rate,
        v2_rate=v2_rate,
        v1_lift=v1_lift,
        v2_lift=v2_lift,
        lift_change=lift_change,
        v2_vs_v1_delta=v2_vs_v1_delta,
        v2_vs_v1_p_value=diff_summary.p_value,
        improved_tasks=improved,
        regressed_tasks=regressed,
        unchanged_tasks=unchanged,
        control_regressions=control_regressions,
        v1_reads=r1,
        v2_reads=r2,
        read_rate_v1=rr1,
        read_rate_v2=rr2,
        tokens_v1=tokens_v1,
        tokens_v2=tokens_v2,
        tokens_delta_v2_vs_v1=tokens_delta,
        latency_ms_v1=lat_v1,
        latency_ms_v2=lat_v2,
        latency_delta_ms_v2_vs_v1=lat_delta,
        shared_baseline=shared_base,
        tasks=transitions,
    )


def compare_runs(
    store: Store,
    v1_run_id: str,
    v2_run_id: str,
    *,
    models: list[str] | None = None,
    review_v1: Path | None = None,
    review_v2: Path | None = None,
    judge_v1: Path | None = None,
    judge_v2: Path | None = None,
) -> CompareReport:
    """Compare two saved experiments (v1 vs v2) evaluated on the exact same suite."""
    if v1_run_id == v2_run_id:
        raise ValueError("Provide two distinct run IDs to compare v1 and v2.")
    v1_plan, v1_actual, v1_checksum, v1_errors = store._verified(v1_run_id)
    v2_plan, v2_actual, v2_checksum, v2_errors = store._verified(v2_run_id)
    if v1_plan.suite.sha256 != v2_plan.suite.sha256:
        raise ValueError("Cannot compare runs with different suites (suite SHA-256 mismatch).")

    shared_models = [m for m in v2_plan.models if m in set(v1_plan.models)]
    if models:
        missing = [m for m in models if m not in shared_models]
        if missing:
            raise ValueError(f"Requested model(s) not present in both runs: {', '.join(missing)}.")
        shared_models = list(models)
    if not shared_models:
        raise ValueError("No overlapping models between the two runs.")

    v1_report = store.report(v1_run_id, review_in=review_v1, judge_in=judge_v1)
    v2_report = store.report(v2_run_id, review_in=review_v2, judge_in=judge_v2)
    v1_grades = _load_grades(
        v1_plan, v1_actual, v1_checksum, review_path=review_v1, judge_path=judge_v1
    )
    v2_grades = _load_grades(
        v2_plan, v2_actual, v2_checksum, review_path=review_v2, judge_path=judge_v2
    )

    warnings: list[str] = []
    identical = v1_plan.skill.sha256 == v2_plan.skill.sha256
    if identical:
        warnings.append("v1 and v2 have identical skill SHA-256 fingerprints.")
    if v1_plan.agent != v2_plan.agent:
        warnings.append(f"Different runners used: v1={v1_plan.agent}, v2={v2_plan.agent}.")
    if v1_plan.runs != v2_plan.runs:
        warnings.append(f"Different repeat counts: v1={v1_plan.runs}, v2={v2_plan.runs}.")

    shared_base = _shared_baseline(
        v1_actual, v2_actual, shared_models, v2_plan.suite, min(v1_plan.runs, v2_plan.runs)
    )
    comparisons = {
        m: _compare_model(
            m,
            v1_plan=v1_plan,
            v2_plan=v2_plan,
            v1_report=v1_report,
            v2_report=v2_report,
            v1_actual=v1_actual,
            v2_actual=v2_actual,
            v1_grades=v1_grades,
            v2_grades=v2_grades,
            shared_base=shared_base,
        )
        for m in shared_models
    }
    status: Literal["complete", "incomplete"] = (
        "complete" if not v1_errors and not v2_errors else "incomplete"
    )
    return CompareReport(
        v1_skill=v1_plan.skill.name,
        v2_skill=v2_plan.skill.name,
        v1_sha256=v1_plan.skill.sha256,
        v2_sha256=v2_plan.skill.sha256,
        v1_run_id=v1_plan.id,
        v2_run_id=v2_plan.id,
        suite_sha256=v2_plan.suite.sha256,
        agent=v2_plan.agent,
        models=shared_models,
        shared_baseline=shared_base,
        identical_skills=identical,
        status=status,
        warnings=warnings,
        comparisons=comparisons,
    )
