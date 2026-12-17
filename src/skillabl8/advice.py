"""Interpret paired availability outcomes without treating discovery as use."""

from collections import Counter
from typing import Literal

from pydantic import BaseModel

from .analysis import Pair, Summary, analyze
from .engine import Trial
from .evidence import TaskEvidence
from .suite import Suite

type Recommendation = Literal["keep", "optimize", "disable", "redundant", "insufficient_evidence"]
type Confidence = Literal["high", "medium", "low"]
type EvidenceBasis = Literal["objective", "human_review", "llm_judge", "none"]
GROUP_NOTE = "Repeated scenario families. Use the family-level effect for decisions."
OVERLAP_NOTE = (
    "The same model helped generate these cases and was evaluated. "
    "Use an independently generated holdout before deciding."
)


class Reads(BaseModel):
    verified: int = 0
    partial: int = 0
    not_observed: int = 0
    unknown: int = 0


class Assessment(BaseModel):
    generator_overlap: bool = False
    recommendation: Recommendation
    confidence: Confidence = "low"
    evidence_basis: EvidenceBasis = "objective"
    internalized: bool = False
    reason: str
    reads: Reads
    target_reads: Reads
    decision_reads: Reads | None
    control_reads: Reads
    # Native events do not expose the tool result sent to the model.
    model_delivery: Literal["unknown"] = "unknown"
    reads_by_task: dict[str, Reads]
    evaluators: dict[str, list[str]]
    targets: Summary
    decision_targets: Summary | None
    can_defer: bool
    controls: Summary | None
    control_regressions: list[str]
    unverified_changes: list[str]


def _advice(
    targets: Summary,
    controls: Summary | None,
    reads: Reads,
    unverified_changes: list[str],
    regressions: list[str],
    finalized: bool,
    synthetic: bool,
    weak_checks: bool,
) -> tuple[Recommendation, str]:
    unsure = "insufficient_evidence"
    if synthetic:
        return unsure, "Synthetic responses cannot support a recommendation."
    if not finalized or targets.incomplete_pairs or (controls and controls.incomplete_pairs):
        return unsure, "Unfinished run or incomplete pairs. Repeat this experiment."
    if not targets.tasks:
        return unsure, "Add target tasks to assess skill relevance."
    if not reads.verified:
        if reads.partial:
            return (
                unsure,
                "Skill was only partially read on target tasks. Inspect whether key sections were missed.",
            )
        if reads.unknown:
            return unsure, "Target read evidence is missing or ambiguous. Skill use is unknown."
        return (
            unsure,
            "No read observed (skill was not triggered on target tasks). Check SKILL.md description and discovery cues.",
        )
    if controls is None:
        return unsure, "Target read observed. Add controls to test for interference."
    if weak_checks:
        return unsure, "Substring-only checks cannot establish task correctness. Add exact checks."
    if targets.verdict == "inconclusive":
        return unsure, "Read observed, no clear target effect. " + targets.reason
    if unverified_changes:
        return unsure, "Some pass/fail changes lack verified reads. Inspect those pairs."
    if not controls.baseline_rate:
        return unsure, "No control passed at baseline. Review control tasks."
    if targets.verdict == "harmful":
        if controls.task_wins:
            return (
                unsure,
                "Targets declined but controls improved. Check the task roles and retest.",
            )
        if targets.task_wins:
            return "optimize", "Targets regressed overall but some improved. Narrow the scope."
        return (
            "disable",
            "Targets regressed consistently with verified process reads.",
        )
    if regressions or targets.task_losses:
        return "optimize", "Target gains came with regressions. Inspect the affected tasks."
    return "keep", "Targets improved with verified process reads and no observed task regression."


def assess(
    suite: Suite,
    pairs: list[Pair],
    enabled: list[Trial],
    *,
    finalized: bool,
    synthetic: bool,
    evidence: TaskEvidence | None,
    model: str = "",
) -> Assessment:
    # Split by the planned task role, never by the agent's decision to read.
    # An enabled arm contributes to read counts only when both arms completed.
    target_ids = {t.id for t in suite.tasks if t.kind == "target"}
    warning = evidence.warning if evidence else None
    generation = suite.generation
    grouped = generation is not None and generation.grouped
    overlap = bool(generation and generation.overlaps(model))
    if not finalized:
        warning = "Run was not finalized."
    target_pairs = [p for p in pairs if p.task_id in target_ids]
    target = analyze(target_pairs, withhold=warning or (GROUP_NOTE if grouped else None))
    control_ids = {t.id for t in suite.tasks if t.kind == "control"}
    off_task = [p for p in pairs if p.task_id in control_ids]
    controls = (
        analyze(
            off_task,
            withhold=warning if not finalized or (evidence and evidence.duplicates) else None,
        )
        if off_task
        else None
    )
    # Keep all raw outcomes for inspection, but never infer an effect from an
    # answer supplied by the candidate. Repeats remain paired within each task.
    replayed = set(evidence.replayed) if evidence else set()
    decision_targets = None
    if evidence and evidence.duplicates:
        decision_targets = analyze([])
    elif replayed or grouped:
        # Variants share one family vote, independent of how many variants we test.
        eligible = [p for p in target_pairs if p.task_id not in replayed]
        if generation and grouped:
            eligible = [
                p.model_copy(update={"task_id": generation.families[p.task_id], "repeat": i})
                for i, p in enumerate(eligible)
            ]
        decision_targets = analyze(
            eligible,
            withhold=warning
            if not finalized or (evidence and not evidence.provenance_checked)
            else None,
        )
    by_task = {t.id: Counter[str]() for t in suite.tasks if t.kind in ("target", "control")}
    enabled = [t for t in enabled if t.task_id in by_task]
    by_pair = {}
    for row in enabled:
        by_task[row.task_id][row.skill_read] += 1
        by_pair[row.task_id, row.repeat] = row.skill_read
    reads = Reads(**Counter(row.skill_read for row in enabled))
    target_reads = Reads(**Counter(row.skill_read for row in enabled if row.task_id in target_ids))
    control_reads = Reads(
        **Counter(row.skill_read for row in enabled if row.task_id not in target_ids)
    )
    regressions = [
        task
        for task, result in (controls.per_task.items() if controls else [])
        if result.enabled_passes < result.baseline_passes
    ]
    unverified = sorted(
        {
            p.task_id
            for p in pairs
            if (p.task_id in target_ids or p.task_id in regressions)
            and p.baseline is not None
            and p.enabled is not None
            and p.baseline != p.enabled
            and by_pair.get((p.task_id, p.repeat)) != "verified"
        }
    )
    weak_checks = any(t.expect.evaluators == ["contains"] for t in suite.tasks)
    basis = decision_targets or target
    eligible_ids = target_ids - replayed if basis.tasks else set()
    decision_reads = (
        Reads(**Counter(row.skill_read for row in enabled if row.task_id in eligible_ids))
        if decision_targets is not None
        else None
    )
    decision, reason = _advice(
        basis,
        controls,
        decision_reads or target_reads,
        unverified,
        regressions,
        finalized and not target.incomplete_pairs,
        synthetic,
        weak_checks,
    )
    if finalized and not synthetic:
        if evidence is None:
            decision = "insufficient_evidence"
            reason = "Legacy record lacks task and read safeguards. Rerun before deciding."
        elif evidence.duplicates or not evidence.provenance_checked:
            decision = "insufficient_evidence"
            reason = evidence.warning or "Review task inputs."
        elif replayed:
            if not basis.tasks:
                decision = "insufficient_evidence"
                reason = "All targets replay skill examples. Add independent cases and answers."
            else:
                if (decision == "keep" and target.task_losses) or (
                    decision == "disable" and target.task_wins
                ):
                    decision = "insufficient_evidence"
                    reason = "Replayed examples and new cases disagree. Inspect both sets."
                reason = (
                    f"Excluded {len(replayed)} example replays. "
                    f"Based on {basis.tasks} new targets. {reason}"
                )
    if grouped and (
        (decision == "keep" and target.task_losses) or (decision == "disable" and target.task_wins)
    ):
        decision, reason = (
            "insufficient_evidence",
            "Individual variants disagree. Check the affected cases.",
        )
    if overlap and not synthetic:
        decision, reason = "insufficient_evidence", OVERLAP_NOTE
    if suite.author and not target_ids:
        decision = "insufficient_evidence"
        reason = "Author cases are descriptive only. Add independent targets and controls before deciding."
    if suite.benchmark and not target_ids:
        decision = "insufficient_evidence"
        reason = "Blind reviews are descriptive only. No independently scored targets."
    if suite.generation and suite.generation.oracle == "blind_rubric" and not target_ids:
        decision = "insufficient_evidence"
        reason = "Blind-rubric generated cases require human review or cross-family LLM judge before deciding."
    if suite.external and suite.external.rubrics and not target_ids:
        decision = "insufficient_evidence"
        reason = "Imported qualitative cases require human review or cross-family LLM judge before deciding."
    # Ties can only defer installation on fully checked, independent tasks.
    can_defer = bool(
        finalized
        and not synthetic
        and not overlap
        and evidence
        and not warning
        and not weak_checks
        and not target.incomplete_pairs
        and basis.tasks >= 6
        and target.ties == target.complete_pairs
        and target_reads.verified == target.complete_pairs
        and controls
        and not controls.incomplete_pairs
        and controls.baseline_rate
        and not regressions
        and not controls.task_wins
    )
    internalized = bool(
        can_defer and target.baseline_rate is not None and target.baseline_rate >= 0.85
    )
    if internalized:
        decision = "redundant"
        reason = (
            "Baseline already solves these tasks with verified skill reads and no observed gain. "
            "Likely internalized on this model."
        )
    elif can_defer and target.baseline_rate == 0.0:
        can_defer = False
        decision = "insufficient_evidence"
        reason = "Both arms failed every target task. Check task difficulty or skill fit."
    basis_kind: EvidenceBasis = "none" if not target_ids else "objective"
    confidence: Confidence = (
        "high"
        if decision in ("keep", "disable", "redundant")
        else ("medium" if decision == "optimize" else "low")
    )
    return Assessment(
        generator_overlap=overlap,
        recommendation=decision,
        confidence=confidence,
        evidence_basis=basis_kind,
        internalized=internalized,
        reason=reason,
        reads=reads,
        target_reads=target_reads,
        decision_reads=decision_reads,
        control_reads=control_reads,
        reads_by_task={key: Reads(**value) for key, value in by_task.items()},
        evaluators={t.id: t.expect.evaluators for t in suite.tasks if t.id in by_task},
        targets=target,
        decision_targets=decision_targets,
        can_defer=can_defer,
        controls=controls,
        control_regressions=regressions,
        unverified_changes=unverified,
    )


def assess_blind(
    suite: Suite,
    target_pairs: list[Pair],
    control_pairs: list[Pair],
    enabled: list[Trial],
    *,
    basis: Literal["human_review", "llm_judge"],
    finalized: bool,
    synthetic: bool,
    evidence: TaskEvidence | None,
    judge_blocked_reason: str | None = None,
    pending_pairs: int = 0,
    model: str = "",
) -> Assessment:
    """Assess shared, universally synthesized, or imported blind-rubric suites."""
    rubrics = suite.all_rubrics
    generation = suite.generation
    grouped = generation is not None and generation.grouped
    overlap = bool(generation and model and generation.overlaps(model))
    target_ids = {tid for tid, r in rubrics.items() if not r.control}
    control_ids = {tid for tid, r in rubrics.items() if r.control}
    target = analyze(target_pairs, withhold=GROUP_NOTE if grouped else None)
    decision_targets = None
    if generation and grouped:
        grouped_pairs = [
            p.model_copy(update={"task_id": generation.families[p.task_id], "repeat": i})
            for i, p in enumerate(target_pairs)
            if p.task_id in generation.families
        ]
        decision_targets = analyze(grouped_pairs)
    eval_targets = decision_targets or target
    controls = analyze(control_pairs) if control_pairs else None
    by_task = {tid: Counter[str]() for tid in target_ids | control_ids}
    scoped = [t for t in enabled if t.task_id in by_task]
    for row in scoped:
        by_task[row.task_id][row.skill_read] += 1
    reads = Reads(**Counter(row.skill_read for row in scoped))
    target_reads = Reads(**Counter(row.skill_read for row in scoped if row.task_id in target_ids))
    control_reads = Reads(**Counter(row.skill_read for row in scoped if row.task_id in control_ids))
    regressions = [
        task
        for task, result in (controls.per_task.items() if controls else [])
        if result.enabled_passes < result.baseline_passes
    ]
    source_label = "blind human review" if basis == "human_review" else "cross-family LLM judge"
    decision: Recommendation = "insufficient_evidence"
    confidence: Confidence = "low"
    internalized = False
    can_defer = False
    reason = f"Awaiting complete {source_label} before deciding."

    if synthetic or not finalized:
        reason = "Unfinished or synthetic run cannot support a blind-review decision."
    elif overlap:
        reason = OVERLAP_NOTE
    elif evidence is None or evidence.duplicates or not evidence.provenance_checked:
        reason = (evidence.warning if evidence else None) or "Review task provenance."
    elif judge_blocked_reason:
        reason = judge_blocked_reason
    elif pending_pairs or target.incomplete_pairs or (controls and controls.incomplete_pairs):
        reason = "Some blind-review pairs remain pending or incomplete."
    elif eval_targets.tasks < 3:
        reason = "Need at least 3 graded target tasks for a blind-review recommendation."
    elif target_reads.verified != target.complete_pairs:
        if target_reads.partial:
            reason = "Skill was only partially read on target tasks."
        elif target_reads.unknown:
            reason = "Target read evidence is ambiguous. Skill use is unknown."
        else:
            reason = "Skill was not triggered on target tasks. Check SKILL.md description."
    elif controls is None or not controls.baseline_rate:
        reason = "Need passing baseline controls to guard against side effects."
    else:
        tier: Confidence = "medium" if eval_targets.tasks >= 6 else "low"
        delta = eval_targets.delta or 0.0
        strong_gain = eval_targets.verdict == "beneficial" or (
            eval_targets.task_wins >= 3 and eval_targets.task_losses == 0 and delta >= 0.5
        )
        strong_loss = eval_targets.verdict == "harmful" or (
            eval_targets.task_losses >= 3 and eval_targets.task_wins == 0 and delta <= -0.5
        )
        if strong_loss:
            if controls.task_wins:
                reason = "Targets declined while controls improved. Check task roles."
            elif eval_targets.task_wins or (grouped and target.task_wins):
                decision = "optimize"
                confidence = tier
                reason = f"Mixed {source_label} results with overall regression. Narrow scope."
            else:
                decision = "disable"
                confidence = tier
                reason = f"Targets regressed under {source_label} with verified process reads."
        elif strong_gain:
            if regressions or eval_targets.task_losses or (grouped and target.task_losses):
                decision = "optimize"
                confidence = tier
                reason = f"Target gains under {source_label} came with regressions."
            else:
                decision = "keep"
                confidence = tier
                reason = f"Targets improved under {source_label} with verified reads and no control regressions."
        elif (
            target.ties == target.complete_pairs
            and not regressions
            and not controls.task_wins
            and target.baseline_rate is not None
            and target.baseline_rate >= 0.85
        ):
            decision = "redundant"
            confidence = tier
            internalized = True
            can_defer = True
            reason = (
                f"Baseline already passes under {source_label} with verified reads and no lift. "
                "Likely internalized on this model."
            )
        else:
            reason = f"No clear directional effect under {source_label}."

    return Assessment(
        generator_overlap=overlap,
        recommendation=decision,
        confidence=confidence,
        evidence_basis=basis,
        internalized=internalized,
        reason=reason,
        reads=reads,
        target_reads=target_reads,
        decision_reads=None,
        control_reads=control_reads,
        reads_by_task={key: Reads(**value) for key, value in by_task.items()},
        evaluators={t.id: t.expect.evaluators for t in suite.tasks if t.id in by_task},
        targets=target,
        decision_targets=decision_targets,
        can_defer=can_defer,
        controls=controls,
        control_regressions=regressions,
        unverified_changes=[],
    )
