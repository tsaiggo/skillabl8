import pytest
from pydantic import ValidationError

from skillabl8.analysis import Pair, analyze


def trial(task: int, baseline: bool | None, enabled: bool | None, repeat: int = 1) -> Pair:
    return Pair(task_id=f"task-{task}", repeat=repeat, baseline=baseline, enabled=enabled)


@pytest.mark.parametrize("improves", [True, False])
def test_exact_two_sided_sign_test(improves: bool) -> None:
    pairs = [trial(i, not improves, improves) for i in range(6)]
    result = analyze(pairs[:5])
    assert result.p_value == 0.0625
    assert result.verdict == "inconclusive"

    result = analyze([*pairs, trial(6, True, True), trial(7, False, False)])
    assert result.p_value == 0.03125
    assert result.verdict == ("beneficial" if improves else "harmful")
    assert result.delta == (0.75 if improves else -0.75)
    assert result.task_ties == result.ties == 2


def test_repeats_are_not_independent_tasks() -> None:
    pairs = [trial(1, False, True, r) for r in range(100)]
    pairs.extend([trial(2, True, False), trial(3, True, False), trial(3, False, True, 2)])
    result = analyze(pairs)
    assert (result.complete_pairs, result.incomplete_pairs) == (103, 0)
    assert (result.wins, result.losses, result.ties) == (101, 2, 0)
    assert result.tasks == 3
    assert (result.task_wins, result.task_losses, result.task_ties) == (1, 1, 1)
    assert result.baseline_rate == result.enabled_rate == 0.5
    assert result.delta == 0
    assert result.p_value == 1
    assert result.verdict == "inconclusive"


def test_incomplete_outcomes_are_not_failed_checks() -> None:
    pairs = [trial(i, False, True) for i in range(10)]
    result = analyze([*pairs, trial(10, None, True), trial(11, False, None)])
    assert (result.tasks, result.complete_pairs, result.incomplete_pairs) == (12, 10, 2)
    assert (result.wins, result.losses, result.ties) == (10, 0, 0)
    assert result.p_value is None
    assert result.verdict == "inconclusive"


@pytest.mark.parametrize("pairs", [[], [trial(0, None, None)]])
def test_missing_evidence_has_no_rates(pairs: list[Pair]) -> None:
    result = analyze(pairs)
    assert result.baseline_rate is result.enabled_rate is result.delta is None
    assert result.p_value is None
    assert result.verdict == "inconclusive"


@pytest.mark.parametrize("passed", [True, False])
def test_equal_performance_does_not_establish_redundancy(passed: bool) -> None:
    result = analyze([trial(i, passed, passed) for i in range(20)])
    assert result.task_ties == 20
    assert result.verdict == "inconclusive"
    assert result.p_value is None


def test_counting_wins_alone_can_miss_a_large_regression() -> None:
    # Nine tiny improvements outweighed by one large regression.
    pairs = [trial(i, False, r == 0, r) for i in range(9) for r in range(10)]
    result = analyze([*pairs, trial(9, True, False)])
    assert result.p_value == 22 / 1024
    assert result.delta == pytest.approx(-0.01)
    assert result.verdict == "inconclusive"


def test_duplicate_trials_and_non_boolean_outcomes_are_rejected() -> None:
    with pytest.raises(ValueError, match="Duplicate"):
        analyze([trial(1, False, True), trial(1, True, False)])
    with pytest.raises(ValidationError):
        Pair.model_validate(dict(task_id="1", repeat=1, baseline="false", enabled=True))
