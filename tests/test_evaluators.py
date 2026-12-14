"""Local evaluators must grade the candidate without trusting or running it."""

import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from skillabl8.suite import Expectations


def test_composes_evaluators_and_keeps_individual_check_names() -> None:
    expect = Expectations(
        answer='{"id": 2}', contains=["id", "absent"], files={"ok.txt": "ok"}, json_equals={"id": 2}
    )
    assert expect.evaluators == ["answer", "contains", "files", "json_equals"]
    assert expect.grade(' {"id":2} ', {"ok.txt": "ok"}) == {
        "answer": False,
        "contains[0]": True,
        "contains[1]": False,
        "file:ok.txt": True,
        "json_equals": True,
    }


def test_json_ignores_only_object_order_and_formatting() -> None:
    expect = Expectations(json_equals={"tag": "A", "data": [3, {"a": True, "b": None}]})
    assert expect.grade('{"data":[3, { "b":null, "a":true }], "tag":"A"}', {}) == {
        "json_equals": True
    }


@pytest.mark.parametrize(
    "bad",
    [
        '{"id":false}',
        '{"id":0.0}',
        '{"id":"0"}',
        '{"ID":0}',
        '{"id":0,"extra":0}',
        '{"id":1,"id":0}',
        '{"id":1,"\\u0069d":0}',
        '{"id":NaN}',
        '{"id":Infinity}',
        '{"id":1e400}',
        '{"id":0}{}',
        '{"id":0,}',
        'Here it is: {"id":0}',
        '```json\n{"id":0}\n```',
        '[{"id":0}]',
        "[" * 2000 + "]" * 2000,
    ],
)
def test_json_invalid_or_unequal_output_fails_the_check(bad: str) -> None:
    assert Expectations(json_equals={"id": 0}).grade(bad, {}) == {"json_equals": False}


@pytest.mark.parametrize(
    ("reference", "candidate"),
    [
        ([{"flag": True}], '[{"flag":1}]'),
        ({"a": "A"}, '{"a":"a"}'),
        ({"a": [1, 2]}, '{"a":[2,1]}'),
        ({"a": {"b": 0}}, '{"a":{"b":3,"b":0}}'),
    ],
)
def test_json_nested_equality(reference, candidate) -> None:
    assert Expectations(json_equals=reference).grade(candidate, {}) == {"json_equals": False}


@pytest.mark.parametrize(
    ("reference", "candidate"),
    [(None, "null"), ({}, "{}"), ([], "[]"), (False, "false"), (0, "0"), ("", '""')],
)
def test_empty_values_are_real_assertions_and_survive_storage(reference, candidate) -> None:
    expect = Expectations(json_equals=reference)
    restored = Expectations.model_validate_json(expect.model_dump_json())
    assert restored.evaluators == ["json_equals"]
    assert restored.grade(candidate, {}) == {"json_equals": True}
    assert restored.grade("invalid", {}) == {"json_equals": False}


@pytest.mark.parametrize("bad", [{"x": math.inf}, [math.nan], {1: "not a string key"}, (1, 2)])
def test_invalid_json_reference_rejected(bad) -> None:
    with pytest.raises(ValidationError):
        Expectations.model_validate({"json_equals": bad})


def test_python_ast_ignores_formatting_but_preserves_syntax_and_additional_code() -> None:
    expect = Expectations(python_ast="def add(a, b):\n    return a + b")
    assert expect.evaluators == ["python_ast"]
    similar = "# Detail\ndef add(a,b): return (a+b)\n"
    assert expect.grade(similar, {}) == {"python_ast": True}
    for different in (
        similar + "\nprint(add(1,2))",
        similar.replace("+", "-"),
        similar.replace("add", "another"),
        "def add(",
        "```py\n" + similar + "```",
        "a=" + "1+" * 3000 + "2",
    ):
        assert expect.grade(different, {}) == {"python_ast": False}


def test_python_never_executes_reference_or_answer(tmp_path: Path) -> None:
    marker = tmp_path / "should-not-exist"
    source = f"from pathlib import Path\nPath({str(marker)!r}).touch()"
    expect = Expectations(python_ast=source)
    assert expect.grade(source, {}) == {"python_ast": True}
    assert not marker.exists()


@pytest.mark.parametrize("bad", ["def (", "", "# no statements", "x = 'a'\x00"])
def test_invalid_reference_code_is_a_suite_error(bad) -> None:
    with pytest.raises(ValidationError):
        Expectations(python_ast=bad)


@pytest.mark.parametrize(
    ("reference", "candidate"),
    [
        (0.0, "1e-400"),
        (0.0, "1e-999999999999999999999999"),
        (0.1, "0.10000000000000001"),
        (1.0, "1.000000000000000000000000000001"),
    ],
)
def test_json_rejects_lossy_numbers(reference: float, candidate: str) -> None:
    assert Expectations(json_equals=reference).grade(candidate, {}) == {"json_equals": False}


@pytest.mark.parametrize("bad", ["\ud800", {"\ud800": "invalid key"}])
def test_json_rejects_unpaired_surrogates_in_references(bad) -> None:
    with pytest.raises(ValidationError):
        Expectations.model_validate({"json_equals": bad})
