"""Turn a verified assessment into advice for the user's specific decision."""

from typing import Literal

from pydantic import BaseModel

from .advice import OVERLAP_NOTE, Assessment, Confidence, EvidenceBasis
from .agent import Arm
from .analysis import Verdict
from .engine import Purpose

type InstalledAction = Literal["keep", "retire", "review", "remove"]
type Action = Literal["install", "skip"] | InstalledAction
type Effect = Verdict | Literal["redundant"]


class Metrics(BaseModel):
    elapsed_ms: float | None
    input_tokens: float | None
    output_tokens: float | None

    @property
    def tokens(self) -> float | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


class Decision(BaseModel):
    generator_overlap: bool = False
    action: Action
    confidence: Confidence = "low"
    evidence_basis: EvidenceBasis = "objective"
    reason: str
    effect: Effect
    target_delta: float | None
    verified_reads: int
    partial_reads: int = 0
    unknown_reads: int
    not_observed_reads: int
    model_delivery: Literal["unknown"]
    target_pairs: int
    tokens_delta: float | None
    latency_delta_ms: float | None


class Upgrade(BaseModel):
    from_model: str
    to_model: str
    action: InstalledAction
    reason: str
    change: float | None


def _delta(before: float | None, after: float | None) -> float | None:
    return None if before is None or after is None else after - before


def _action(purpose: Purpose, result: Assessment, complete: bool) -> tuple[Action, str]:
    if not complete:
        return "review", "Incomplete run. Repeat the missing comparisons before deciding."
    trying = purpose == "try"
    if result.recommendation == "keep":
        return ("install" if trying else "keep"), result.reason
    if result.recommendation == "redundant":
        return ("skip" if trying else "retire"), result.reason
    if result.recommendation == "disable":
        if trying:
            return "skip", result.reason
        return "remove", result.reason + " Retest before removal on this model."
    if trying and result.can_defer:
        return "skip", "No observed gain on these tasks. Defer installation and test more cases."
    return "review", result.reason


def decide(
    purpose: Purpose, result: Assessment, metrics: dict[Arm, Metrics], *, complete: bool
) -> Decision:
    """Quality is measured on targets. Costs cover every complete pair, including controls."""
    action, reason = _action(purpose, result, complete)
    before, after = metrics["baseline"], metrics["enabled"]
    targets = result.decision_targets or result.targets
    reads = result.decision_reads or result.target_reads
    effect: Effect = "redundant" if result.recommendation == "redundant" else targets.verdict
    return Decision(
        generator_overlap=result.generator_overlap,
        action=action,
        confidence=result.confidence if complete else "low",
        evidence_basis=result.evidence_basis,
        reason=reason,
        effect=effect,
        target_delta=targets.delta,
        verified_reads=reads.verified,
        partial_reads=reads.partial,
        unknown_reads=reads.unknown,
        not_observed_reads=reads.not_observed,
        model_delivery=result.model_delivery,
        target_pairs=targets.complete_pairs,
        tokens_delta=_delta(before.tokens, after.tokens),
        latency_delta_ms=_delta(before.elapsed_ms, after.elapsed_ms),
    )


def compare_upgrade(
    models: list[str], decisions: dict[str, Decision], *, complete: bool
) -> Upgrade:
    """Descriptive change between two within-model effects on the same suite."""
    old, new = models
    before, after = decisions[old], decisions[new]
    change = _delta(before.target_delta, after.target_delta) if complete else None
    action: InstalledAction = "review"
    reason = after.reason
    if not complete:
        reason = "Incomplete comparison. Inspect each model and repeat missing trials."
    elif before.generator_overlap or after.generator_overlap:
        reason = OVERLAP_NOTE
    elif after.action == "keep":
        action = "keep"
        reason = (
            "The skill still helps."
            if before.action == "keep"
            else "The skill helps on the new model."
        )
    elif after.action == "retire":
        action = "retire"
        reason = (
            "The old model benefited, but the new model already solves these tasks without the skill. "
            "Likely internalized; safe to retire on the new model."
            if before.action == "keep"
            else "Baseline already solves these tasks on the new model. Likely internalized; safe to retire."
        )
    elif after.action == "remove":
        action = "remove"
        reason = (
            "Retest before removing on the new model. The old model still benefits."
            if before.action == "keep"
            else after.reason
        )
    elif before.action == "keep":
        reason = "The old model benefited. The new result needs review before any removal."
    return Upgrade(from_model=old, to_model=new, action=action, reason=reason, change=change)
