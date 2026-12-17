"""Validate and reconcile two blind, independently ordered rubric judgments."""

import re
from typing import Literal, Self
from unicodedata import category

from pydantic import Field, model_validator

from .suite import StrictModel

_INVALID = "Invalid judge verdict. Check rubric coverage and answer quotes."


def has_visible_text(text: object) -> bool:
    # A combining mark or zero-width formatting character alone is not evidence.
    return isinstance(text, str) and any(category(c)[0] in "LNPS" for c in text)


class Check(StrictModel):
    index: int = Field(ge=1)
    verdict: Literal["pass", "fail", "uncertain"]
    reason: str = Field(min_length=1, max_length=512)
    evidence: str = Field(max_length=512)

    @model_validator(mode="after")
    def check_text(self) -> Self:
        if not any(c.isalnum() for c in self.reason):
            raise ValueError(_INVALID)
        # Omissions can explain a negative or uncertain result without a quote.
        if (self.verdict == "pass" or self.evidence) and not has_visible_text(self.evidence):
            raise ValueError(_INVALID)
        return self


class Verdict(StrictModel):
    A: list[Check] = Field(min_length=1)
    B: list[Check] = Field(min_length=1)


def _ratings(checks: list[Check], count: int) -> list[str]:
    if not count or len(checks) != count or any(c.index != i for i, c in enumerate(checks, 1)):
        raise ValueError(_INVALID)
    return [c.verdict for c in checks]


def _quote_matches(evidence: str, answer: str) -> bool:
    """Match verbatim or whitespace-normalized contiguous quotes without ignoring case or accents."""
    if not evidence:
        return True
    if evidence in answer:
        return True
    norm_quote = re.sub(r"\s+", " ", evidence.strip())
    norm_answer = re.sub(r"\s+", " ", answer.strip())
    return bool(norm_quote) and norm_quote in norm_answer


def validate_verdict(raw: dict, criteria: list[str], a: str, b: str) -> Verdict:
    """Require one ordered result per criterion and literal, side-specific quotes."""
    if (
        not isinstance(raw, dict)
        or not isinstance(criteria, list)
        or not all(has_visible_text(c) for c in criteria)
        or not isinstance(a, str)
        or not isinstance(b, str)
    ):
        raise ValueError(_INVALID)
    try:
        verdict = Verdict.model_validate(raw)
    except ValueError:
        # Even a validation error's field path can include a private generated key.
        raise ValueError(_INVALID) from None
    left = _ratings(verdict.A, len(criteria))
    right = _ratings(verdict.B, len(criteria))
    if a == b and any({x, y} == {"pass", "fail"} for x, y in zip(left, right, strict=True)):
        raise ValueError(_INVALID)
    for checks, answer in ((verdict.A, a), (verdict.B, b)):
        if any(not _quote_matches(check.evidence, answer) for check in checks):
            raise ValueError(_INVALID)
    return verdict


def validate_visual_verdict(
    raw: dict,
    criteria: list[str],
    a_rendered: bool,
    b_rendered: bool,
    *,
    identical: bool = False,
) -> Verdict:
    """Require ordered rubric coverage, grounded visual evidence, and render consistency."""
    if (
        not isinstance(raw, dict)
        or not isinstance(criteria, list)
        or not all(has_visible_text(c) for c in criteria)
        or type(a_rendered) is not bool
        or type(b_rendered) is not bool
    ):
        raise ValueError(_INVALID)
    try:
        verdict = Verdict.model_validate(raw)
    except ValueError:
        raise ValueError(_INVALID) from None
    left = _ratings(verdict.A, len(criteria))
    right = _ratings(verdict.B, len(criteria))
    if (not a_rendered and "pass" in left) or (not b_rendered and "pass" in right):
        raise ValueError(_INVALID)
    if identical and any({x, y} == {"pass", "fail"} for x, y in zip(left, right, strict=True)):
        raise ValueError(_INVALID)
    return verdict


def reconcile(
    forward: Verdict, reverse: Verdict
) -> tuple[Literal["scored", "uncertain", "disagreement"], tuple[bool, bool] | None]:
    """Compare individual judgments in the original answer order before scoring."""
    count = len(forward.A)
    a, b = _ratings(forward.A, count), _ratings(forward.B, count)
    swapped_a, swapped_b = _ratings(reverse.B, count), _ratings(reverse.A, count)
    if any("uncertain" in ratings for ratings in (a, b, swapped_a, swapped_b)):
        return "uncertain", None
    if a != swapped_a or b != swapped_b:
        return "disagreement", None
    return "scored", (all(x == "pass" for x in a), all(x == "pass" for x in b))
