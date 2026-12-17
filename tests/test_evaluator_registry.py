"""The declared checks, CLI routes and local execution share one trusted registry."""

from dataclasses import FrozenInstanceError
from types import MappingProxyType

import pytest
from pydantic import ValidationError

from skillabl8 import evaluators
from skillabl8.suite import Expectations


def test_registry_is_immutable_and_marks_nonlocal_routes() -> None:
    registry = evaluators.EVALUATORS
    assert isinstance(registry, MappingProxyType)
    assert all(spec.description for spec in registry.values())
    with pytest.raises(FrozenInstanceError):
        registry["visual"].__setattr__("available", False)
    assert registry["manual"].mode == "human" and registry["manual"].available
    assert registry["judge"].mode == "model" and registry["judge"].available
    assert registry["visual"].mode == "visual" and registry["visual"].available
    for spec in registry.values():
        assert (spec.bind is not None) == (spec.available and spec.mode == "local")


def test_displayed_local_routes_match_the_bound_checks_in_order() -> None:
    expect = Expectations(
        python_ast="1", files={"a.txt": "1"}, json_equals=1, contains=["1"], answer="1"
    )
    local = [name for name, spec in evaluators.EVALUATORS.items() if spec.mode == "local"]
    assert local == ["answer", "contains", "files", "json_equals", "python_ast"]
    assert evaluators.available_routes(expect) == expect.evaluators == local
    assert list(evaluators.select_evaluators(expect)) == local
    assert list(expect.grade("1", {"a.txt": "1"})) == [
        "answer",
        "contains[0]",
        "file:a.txt",
        "json_equals",
        "python_ast",
    ]
    assert expect.score("1", {"a.txt": "1"})[1] is True
    assert expect.score("1", {})[1] is False


def test_explicit_json_null_is_distinct_from_omission() -> None:
    for expect, routes in (
        (Expectations(answer="null"), ["answer"]),
        (Expectations(answer="null", json_equals=None), ["answer", "json_equals"]),
    ):
        restored = Expectations.model_validate_json(expect.model_dump_json())
        assert evaluators.available_routes(restored) == routes
        assert restored.grade("null", {}) == dict.fromkeys(routes, True)


def test_manual_answers_stay_pending_even_when_review_routes_exist() -> None:
    expect = Expectations(manual=True)
    assert evaluators.available_routes(expect) == ["manual", "judge"]
    assert evaluators.select_evaluators(expect) == {}
    assert expect.score("candidate", {}) == ({}, None)
    with pytest.raises(ValidationError):
        Expectations(manual=True, json_equals=None)


@pytest.mark.parametrize("field", ["visual", "judge", "plugin", "command", "module"])
def test_suite_cannot_activate_nonlocal_or_unknown_checks(field: str) -> None:
    with pytest.raises(ValidationError):
        Expectations.model_validate({"answer": "ok", field: "untrusted"})
