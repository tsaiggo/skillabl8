"""Recompute the labels directly from the inputs shown to the agent."""

import json
from collections import Counter
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

import pytest

from skillabl8.suite import Suite
from skillabl8.test_design import test_design_cases as cases_for


@pytest.mark.parametrize(
    "description",
    [
        "Get best practices for JUnit 5 unit testing, including data-driven tests.",
        "A unit testing framework. Use when writing tests, mocking, configuring coverage.",
        "Convert fixed bugs and git fix history into property-based tests.",
        "Use only when the user explicitly asks for TDD. Skip when setup is expensive.",
        "Use when implementing robust test suites for backend applications.",
        "Create unit tests for modules.",
        "Generate high-quality regression tests.",
        "Design test cases for a new feature.",
        "Property-based testing with a focus on invariants.",
        "Use when changing behavior.\nTest-Driven Development (TDD)",
        "为函数编写单元测试。",
        "根据修复历史设计回归测试。",
        "测试用例设计和边界值分析。",
        "使用测试驱动开发实现功能。",
    ],
)
def test_explicit_test_authoring_scope(description: str) -> None:
    assert cases_for(description) is not None


@pytest.mark.parametrize(
    "description",
    [
        "Run existing unit tests and report failures.",
        "Write code and run its unit tests.",
        "Write the premise down and test it directly.",
        "Summarize property-based testing failures.",
        "Explain how to write unit tests.",
        "Review test case design.",
        "Never generate unit tests.",
        "Do not write tests. Only configure coverage.",
        "Write integration tests for a remote endpoint.",
        "Write end-to-end tests for checkout.",
        "A stress test for plans and interview questions.",
        "Fix flaky tests, investigate failures and inspect snapshots.",
        "Turn vague engineering wishes into plans.",
        "Track CI runs and coverage.",
        "Improve TDD documentation.",
        "TDD documentation and background.",
        "Introduction to property-based tests.",
        "Write tests for a marketing campaign.",
        "重写程序并运行单元测试。",
        "test-driven-development",
        "只需运行单元测试并整理结果。",
        "不要编写单元测试。",
        "讲解测试驱动开发的历史。",
        "设计一个涉及测试报告的仪表板。",
        "",
    ],
)
def test_no_inferred_test_design_from_generic_mentions(description: str) -> None:
    assert cases_for(description) is None


def _misses(sequence: str, *, update_on_hit: bool) -> int:
    touched: dict[str, int] = {}
    misses = 0
    for time, key in enumerate(sequence):
        if key not in touched:
            misses += 1
            if len(touched) == 2:
                del touched[min(touched, key=touched.__getitem__)]
        elif not update_on_hit:
            continue
        touched[key] = time
    return misses


def _detects_bug(task_id: str, value) -> bool:
    match task_id:
        case "test-bounds":
            index, size = value
            return (index in range(size)) != (1 <= index <= size)
        case "test-multiplicity":
            a, b = value
            return (Counter(a) == Counter(b)) != (len(a) == len(b) and set(a) == set(b))
        case "test-cache":
            return _misses(value, update_on_hit=True) != _misses(value, update_on_hit=False)
        case "test-rounding":
            amount = Decimal(value) / 100
            return amount.quantize(1, ROUND_HALF_UP) != amount.quantize(1, ROUND_HALF_EVEN)
        case "test-overlap":
            text, pattern = value
            hits = sum(text.startswith(pattern, i) for i in range(len(text)))
            return hits != text.count(pattern)
        case "test-roundtrip":
            encoded = "|".join(value)
            return ([] if not encoded else encoded.split("|")) != value
        case _:
            raise AssertionError(f"No independent oracle for {task_id}")


@pytest.mark.parametrize("purpose", ["Design test cases.", "编写单元测试。"])
def test_all_labels_follow_from_public_inputs_and_require_exact_selection(purpose: str) -> None:
    suite = cases_for(purpose + " PRIVATE_SENTINEL")
    assert suite is not None
    assert suite == cases_for(purpose)
    assert "PRIVATE_SENTINEL" not in suite.model_dump_json()
    assert Suite.model_validate_json(suite.model_dump_json()).sha256 == suite.sha256
    targets = [t for t in suite.tasks if t.kind == "target"]
    controls = [t for t in suite.tasks if t.kind == "control"]
    assert len(targets) == 6
    assert len(controls) == 1
    for task in targets:
        inputs = json.loads(task.prompt.splitlines()[-1])
        failures = [label for label, value in inputs.items() if _detects_bug(task.id, value)]
        assert 0 < len(failures) < len(inputs)
        assert task.expect.evaluators == ["json_equals"]
        assert task.expect.json_equals == failures
        assert task.expect.grade(json.dumps(failures), {}) == {"json_equals": True}
        for incorrect in ([], failures[1:], list(inputs), failures * 2):
            assert task.expect.grade(json.dumps(incorrect), {}) == {"json_equals": False}

    control = controls[0]
    rows = json.loads(control.prompt.splitlines()[-1])
    skipped = [label for label, status in rows if status == "skipped"]
    assert control.expect.grade(json.dumps(skipped), {}) == {"json_equals": True}
    assert control.expect.grade(json.dumps(sorted(skipped)), {}) == {"json_equals": False}
