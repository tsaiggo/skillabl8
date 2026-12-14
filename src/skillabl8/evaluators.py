"""Local checks selected by a task's reference data. Never execute a candidate."""

from __future__ import annotations

import ast
import json
import math
from collections.abc import Callable
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING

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


def select_evaluators(expect: Expectations) -> dict[str, Evaluator]:
    """Bind only declared checks. Display and grading use the same ordered selection."""
    selected: dict[str, Evaluator] = {}
    if expect.answer is not None:
        selected["answer"] = partial(_answer, expect.answer)
    if expect.contains:
        selected["contains"] = partial(_contains, expect.contains)
    if expect.files:
        selected["files"] = partial(_files, expect.files)
    if "json_equals" in expect.model_fields_set:
        selected["json_equals"] = partial(_json_equals, expect.json_equals)
    if expect.python_ast is not None:
        selected["python_ast"] = partial(_python_ast, expect.python_ast)
    return selected
