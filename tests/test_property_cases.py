"""Exercise the finite oracles, including inputs other than the reported incident."""

import json
import re

import pytest

from skillabl8.property_cases import FAMILIES, _solve, build_property
from skillabl8.suite import Suite

# Original independently enumerated fixture, at seed 0. Match the actual property
# text, never the original option letter, since answer positions are shuffled.
CASES = {
    "pagination": (50, 45, "(y − 1)"),
    "split": (41, 27, "sum(y) = n"),
    "stable-distinct": (121, 68, "first positions"),
    "clock": (576, 276, "0 ≤ y < 24"),
    "form-codec": (40, 25, "y = x"),
    "retry": (364, 228, "distinct IDs"),
    "intervals": (225, 40, "share an integer"),
    "version-order": (256, 96, "m − n > 0"),
}


def test_bounded_answers_and_exact_grading():
    assert set(FAMILIES) == set(CASES)
    tasks = []
    for family, (size, defects, property_text) in CASES.items():
        task, count, broken = build_property(family, 0, False)
        assert (count, broken) == (size, defects)
        assert (task.id, task.kind) == ("prop-" + family, "target")
        options = dict(re.findall(r"^([A-D])\. (.+)$", task.prompt, re.M))
        assert len(set(options.values())) == 4
        (correct,) = [letter for letter, text in options.items() if property_text in text]
        assert task.expect.json_equals == [correct]
        for answer in (["A"], ["B"], ["C"], ["D"], [correct] * 2, correct, []):
            assert task.expect.grade(json.dumps(answer), {}) == {"json_equals": answer == [correct]}
        tasks.append(task)
    suite = Suite(version=1, tasks=tasks)
    assert Suite.model_validate_json(suite.model_dump_json()).sha256 == suite.sha256


@pytest.mark.parametrize("family", FAMILIES)
def test_reproducible_scenarios_vary_in_content_and_not_just_option_order(family: str):
    statements = set()
    positions = set()
    for seed in (0, 1, 2, 3, 4, 5, 42, 2**31 - 1):
        result = build_property(family, seed, False)
        assert result == build_property(family, seed, False)
        en, size, broken = result
        cn, count, defects = build_property(family, seed, True)
        assert 1 < broken < size
        assert (size, broken, en.expect) == (count, defects, cn.expect)
        assert "修复" in cn.prompt and "修复" not in en.prompt
        statements.add(en.prompt.partition("\nA. ")[0])
        positions.add(en.expect.model_dump_json())
    assert len(statements) >= 5
    assert len(positions) >= 2


def test_invalid_scenarios_have_no_answer_key():
    def exact(x: int, y: int) -> bool:
        return x == y

    def negative(x: int, y: int) -> bool:
        return y < 0

    def always(x: int, y: int) -> bool:
        return True

    def seed_only(x: int, y: int) -> bool:
        return x != 0 or y == 0

    # Rows are (input, fixed output, previous output). A rule must accept
    # every correct output, reject every error, and catch more than one input.
    rows = [(0, 0, 1), (1, 1, 2), (2, 2, 2)]
    checks = [negative, always, seed_only, exact]
    assert _solve(rows, checks) == 3
    for invalid in ([negative, always, seed_only, always], [exact, negative, exact, seed_only]):
        with pytest.raises(ValueError):
            _solve(rows, invalid)
    for sparse in ([], rows[2:], rows[:1], rows[:1] * 2):
        with pytest.raises(ValueError):
            _solve(sparse, [exact, negative, negative, negative])


def test_unknown_family_and_out_of_range_seeds_are_rejected():
    with pytest.raises(ValueError):
        build_property("arbitrary", 0, False)
    for seed in (-1, 2**31, True):
        with pytest.raises(ValueError):
            build_property(FAMILIES[0], seed, False)


@pytest.mark.parametrize("family", FAMILIES)
def test_incident_override_selects_an_actual_failure_without_choosing_the_key(family: str):
    task, size, broken = build_property(family, 0, False)
    first, count, defects = build_property(family, 0, False, incident=0)
    second, _, _ = build_property(family, 0, False, incident=1)
    wrapped, _, _ = build_property(family, 0, False, incident=broken)
    assert (size, broken) == (count, defects)
    assert first == wrapped
    assert first.expect == second.expect == task.expect
    assert first.prompt.splitlines()[1] != second.prompt.splitlines()[1]
    assert first.prompt.splitlines()[2:] == task.prompt.splitlines()[2:]
    for row in [first, second]:
        _, old, corrected = json.loads(row.prompt.splitlines()[1].split("] ", 1)[1])
        assert old != corrected
    if family == "pagination":
        assert "[1, 0, 1]" in first.prompt and "[2, 0, 1]" in second.prompt
    for invalid in (-1, True):
        with pytest.raises(ValueError):
            build_property(family, 0, False, incident=invalid)
