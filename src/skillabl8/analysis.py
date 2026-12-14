"""Paired pass-rate changes for one skill, model, and task suite."""

from collections import Counter
from fractions import Fraction
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type Verdict = Literal["beneficial", "harmful", "inconclusive"]


class Pair(BaseModel):
    """One planned comparison. Use None for missing or failed execution, False for a failed check."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    task_id: str = Field(min_length=1)
    repeat: int = Field(ge=0)
    baseline: bool | None
    enabled: bool | None


class TaskResult(BaseModel):
    complete_pairs: int
    incomplete_pairs: int
    baseline_passes: int
    enabled_passes: int


class Summary(BaseModel):
    tasks: int
    per_task: dict[str, TaskResult]
    complete_pairs: int
    incomplete_pairs: int
    wins: int
    losses: int
    ties: int
    task_wins: int
    task_losses: int
    task_ties: int
    baseline_rate: float | None
    enabled_rate: float | None
    delta: float | None
    p_value: float | None
    verdict: Verdict
    reason: str


def _decision(
    wins: int, losses: int, delta: float | None, incomplete: int
) -> tuple[Verdict, str, float | None]:
    if incomplete:
        return "inconclusive", "Incomplete pairs. Reported rates use complete pairs only.", None
    if delta is None:
        return "inconclusive", "No paired trials supplied.", None
    if not (wins or losses):
        return "inconclusive", "All tasks tied. This does not establish equivalence.", None

    # Import only for inference so listing skills does not load SciPy.
    from scipy.stats import binomtest

    p = float(binomtest(wins, wins + losses, p=0.5, alternative="two-sided").pvalue)
    if p >= 0.05:
        return "inconclusive", "Insufficient evidence of a consistent direction across tasks.", p
    if wins > losses and delta > 0:
        return "beneficial", "Task wins and the mean pass-rate change favor the skill.", p
    if losses > wins and delta < 0:
        return "harmful", "Task losses and the mean pass-rate change favor the baseline.", p
    return "inconclusive", "Task direction and mean pass-rate change disagree.", p


def analyze(pairs: list[Pair], *, withhold: str | None = None) -> Summary:
    """Count pair outcomes and weight tasks equally regardless of repeat count.

    Each task contributes the sign of its mean paired difference. The exact
    two-sided sign test assumes independent tasks and excludes tied tasks.
    Its p-value measures directional evidence, not the size of the effect.
    Include every planned pair, even when an arm has no result.
    """
    counts: Counter[str] = Counter()
    baseline: Counter[str] = Counter()
    enabled: Counter[str] = Counter()
    seen: set[tuple[str, int]] = set()
    wins = losses = 0
    for pair in pairs:
        key = (pair.task_id, pair.repeat)
        if key in seen:
            raise ValueError(f"Duplicate task and repeat: {key!r}")
        seen.add(key)
        if pair.baseline is None or pair.enabled is None:
            continue
        counts[pair.task_id] += 1
        baseline[pair.task_id] += pair.baseline
        enabled[pair.task_id] += pair.enabled
        wins += pair.enabled and not pair.baseline
        losses += pair.baseline and not pair.enabled

    planned = Counter(pair.task_id for pair in pairs)
    complete = counts.total()
    incomplete = len(pairs) - complete
    task_wins = sum(enabled[t] > baseline[t] for t in counts)
    task_losses = sum(enabled[t] < baseline[t] for t in counts)
    baseline_rate = enabled_rate = delta = None
    if counts:
        # Preserve exact ties when tasks have different numbers of repeats.
        base = mean(Fraction(baseline[t], n) for t, n in counts.items())
        skill = mean(Fraction(enabled[t], n) for t, n in counts.items())
        baseline_rate, enabled_rate, delta = float(base), float(skill), float(skill - base)
    if withhold:
        verdict, reason, p_value = "inconclusive", withhold, None
    else:
        verdict, reason, p_value = _decision(task_wins, task_losses, delta, incomplete)
    return Summary(
        tasks=len(planned),
        per_task={
            task: TaskResult(
                complete_pairs=counts[task],
                incomplete_pairs=total - counts[task],
                baseline_passes=baseline[task],
                enabled_passes=enabled[task],
            )
            for task, total in planned.items()
        },
        complete_pairs=complete,
        incomplete_pairs=incomplete,
        wins=wins,
        losses=losses,
        ties=complete - wins - losses,
        task_wins=task_wins,
        task_losses=task_losses,
        task_ties=len(counts) - task_wins - task_losses,
        baseline_rate=baseline_rate,
        enabled_rate=enabled_rate,
        delta=delta,
        p_value=p_value,
        verdict=verdict,
        reason=reason,
    )
