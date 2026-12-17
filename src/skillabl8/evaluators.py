"""Local checks selected by a task's reference data. Never execute a candidate."""

from __future__ import annotations

import ast
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import JsonValue

if TYPE_CHECKING:
    from .suite import Expectations


type Outputs = dict[str, str | None]
type Evaluator = Callable[[str, Outputs], dict[str, bool]]


def _unique_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def validate_json(value: JsonValue) -> JsonValue:
    # Reject non-finite numbers and unpaired surrogates before persisting a reference.
    json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return value


def _json_float(source: str) -> float:
    # Don't round an unequal answer (or underflow it to zero) into a passing one.
    number = float(source)
    if not math.isfinite(number) or Decimal(source) != Decimal(str(number)):
        raise ValueError("JSON number outside supported precision")
    return number


def parse_json(source: str) -> JsonValue:
    """Parse a whole JSON value, rejecting ambiguous data even inside nested objects."""
    try:
        data = json.loads(source, object_pairs_hook=_unique_object, parse_float=_json_float)
        return validate_json(data)
    except (RecursionError, ArithmeticError) as exc:
        raise ValueError("JSON exceeds parser limits") from exc


def _json_equals(expected: JsonValue, answer: str, _: Outputs) -> dict[str, bool]:
    try:
        # Python's == conflates bool, int and float, even deep inside a list or object.
        actual = json.dumps(parse_json(answer), sort_keys=True)
        passed = actual == json.dumps(expected, sort_keys=True)
    except (ValueError, RecursionError):
        passed = False
    return {"json_equals": passed}


def python_structure(source: str) -> str:
    """Compare the entire module, omitting only source location and formatting."""
    try:
        tree = ast.parse(source)
        if not tree.body:
            raise ValueError("Expected at least one Python statement")
        return ast.dump(tree)
    except (SyntaxError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid or overly complex Python source") from exc


def _python_ast(expected: str, answer: str, _: Outputs) -> dict[str, bool]:
    try:
        passed = python_structure(answer) == python_structure(expected)
    except ValueError:
        passed = False
    return {"python_ast": passed}


def _answer(expected: str, answer: str, _: Outputs) -> dict[str, bool]:
    return {"answer": answer.strip() == expected.strip()}


def _contains(phrases: list[str], answer: str, _: Outputs) -> dict[str, bool]:
    return {f"contains[{i}]": phrase in answer for i, phrase in enumerate(phrases)}


def _files(expected: dict[str, str], _: str, files: Outputs) -> dict[str, bool]:
    return {f"file:{name}": files.get(name) == value for name, value in expected.items()}


@dataclass(frozen=True, slots=True)
class EvaluatorSpec:
    """Only trusted local checks bind a callable. Other routes require separate review."""

    description: str
    mode: Literal["local", "human", "model", "visual", "sandbox"]
    available: bool = True
    bind: Callable[[Expectations], Evaluator | None] | None = None


# Order is part of the reporting contract. Never import handlers named in a suite.
EVALUATORS: Final[Mapping[str, EvaluatorSpec]] = MappingProxyType(
    {
        "answer": EvaluatorSpec(
            "Compare the answer after trimming surrounding whitespace.",
            "local",
            bind=lambda e: partial(_answer, e.answer) if e.answer is not None else None,
        ),
        "contains": EvaluatorSpec(
            "Check each required substring.",
            "local",
            bind=lambda e: partial(_contains, e.contains) if e.contains else None,
        ),
        "files": EvaluatorSpec(
            "Compare declared output files with their expected text.",
            "local",
            bind=lambda e: partial(_files, e.files) if e.files else None,
        ),
        "json_equals": EvaluatorSpec(
            "Compare complete JSON values, preserving types and array order.",
            "local",
            bind=lambda e: (
                partial(_json_equals, e.json_equals)
                if "json_equals" in e.model_fields_set
                else None
            ),
        ),
        "python_ast": EvaluatorSpec(
            "Compare Python syntax trees without executing code.",
            "local",
            bind=lambda e: partial(_python_ast, e.python_ast) if e.python_ast is not None else None,
        ),
        "manual": EvaluatorSpec("Review blinded pairs using a private sheet.", "human"),
        "judge": EvaluatorSpec("Opt into two blinded model evaluations per pair.", "model"),
        "visual": EvaluatorSpec(
            "Render self-contained HTML at fixed viewports for blind visual review.",
            "visual",
            available=True,
        ),
        "command": EvaluatorSpec(
            "Run a test or build command inside an opt-in Layer 2 sandbox (Docker or isolated local).",
            "sandbox",
            available=True,
        ),
    }
)


def select_evaluators(expect: Expectations) -> dict[str, Evaluator]:
    """Bind only declared local checks, including explicit JSON null."""
    selected: dict[str, Evaluator] = {}
    for name, spec in EVALUATORS.items():
        if spec.available and spec.mode == "local" and spec.bind is not None:
            if evaluator := spec.bind(expect):
                selected[name] = evaluator
    return selected


def available_routes(expect: Expectations) -> list[str]:
    """Describe local checks or the alternative opt-in routes for a pending pair."""
    if not expect.manual:
        routes = list(select_evaluators(expect))
        if expect.command is not None:
            routes.append("command")
        return routes
    return [
        name
        for name, spec in EVALUATORS.items()
        if spec.available and spec.mode in ("human", "model")
    ]
