"""A blind judge must quote each answer and agree after the labels are swapped."""

import pytest

from skillabl8.judge_verdict import Verdict, reconcile, validate_verdict

_CRITERIA = ["State the cause", "Offer a fix"]
_A = "PRIVATE-A: café closed.\nTry again later."
_B = "PRIVATE-B: 店铺歇业。可稍后重试。"


def _checks(*ratings: str, quote: str) -> list[dict]:
    return [
        {"index": i, "verdict": rating, "reason": "符合该项要求", "evidence": quote}
        for i, rating in enumerate(ratings, 1)
    ]


def _raw() -> dict:
    return {
        "A": _checks("pass", "pass", quote="café"),
        "B": _checks("pass", "fail", quote="店铺"),
    }


def test_verbatim_evidence_and_unicode_length_boundaries():
    quote = " 光" * 256
    raw = {"A": _checks("pass", quote=quote), "B": _checks("fail", quote="")}
    raw["A"][0]["reason"] = "文" * 512
    verdict = validate_verdict(raw, ["Meaning"], "quoted " + quote, "")
    assert isinstance(verdict, Verdict)
    assert verdict.model_dump() == raw


@pytest.mark.parametrize("rating", ["fail", "uncertain"])
def test_missing_information_can_have_an_empty_quote_but_requires_a_reason(rating):
    raw = {"A": _checks("pass", quote="Yes"), "B": _checks(rating, quote="")}
    raw["B"][0]["reason"] = "The response omits the required detail."
    result = validate_verdict(raw, ["Answer yes"], "Yes", "")
    assert result.B[0].verdict == rating
    del raw["B"][0]["evidence"]
    with pytest.raises(ValueError):
        validate_verdict(raw, ["Answer yes"], "Yes", "")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("index", True),
        ("index", "1"),
        ("index", 1.0),
        ("index", 0),
        ("index", 2),
        ("verdict", True),
        ("verdict", "Pass"),
        ("verdict", "unknown"),
        ("reason", ""),
        ("reason", "\n\u200b \t"),
        ("reason", "..."),
        ("reason", "r" * 513),
        ("reason", 1),
        ("evidence", ""),
        ("evidence", "\n"),
        ("evidence", "e" * 513),
        ("evidence", None),
        ("evidence", "PRIVATE-B"),
        ("evidence", "State the cause"),
        ("evidence", "CAFE"),
        ("evidence", "cafe\u0301"),
        ("evidence", "closed. later."),
        ("PRIVATE-extra-field", "ignored"),
    ],
)
def test_strict_fields_and_exact_quote_from_correct_answer(key, value):
    raw = _raw()
    raw["A"][0][key] = value
    with pytest.raises(ValueError) as exc:
        validate_verdict(raw, _CRITERIA, _A + "e" * 513, _B)
    assert "PRIVATE" not in str(exc.value)


@pytest.mark.parametrize("rating", ["pass", "fail", "uncertain"])
def test_nonempty_evidence_must_be_visible_and_from_the_right_answer(rating):
    raw = _raw()
    raw["B"][0]["verdict"] = rating
    for quote in ("PRIVATE-A", "\u200b", "\ufe0f", " "):
        raw["B"][0]["evidence"] = quote
        with pytest.raises(ValueError):
            validate_verdict(raw, _CRITERIA, _A, _B + " \u200b\ufe0f")


@pytest.mark.parametrize("change", ["missing", "extra", "duplicate", "order", "labels", "field"])
def test_coverage_is_ordered_and_exhaustive(change):
    raw = _raw()
    if change == "missing":
        raw["B"].pop()
    elif change == "extra":
        raw["A"].append(dict(raw["A"][0], index=3))
    elif change == "duplicate":
        raw["B"][1]["index"] = 1
    elif change == "order":
        raw["A"].reverse()
    elif change == "labels":
        raw["a"] = raw.pop("A")
    else:
        raw["PRIVATE-explanation"] = "PRIVATE-content"
    with pytest.raises(ValueError) as exc:
        validate_verdict(raw, _CRITERIA, _A, _B)
    assert "PRIVATE" not in str(exc.value)


@pytest.mark.parametrize("criteria", [[], ["only one"], ["a", " "], ["a", 1], "ab"])
def test_criteria_must_be_a_nonempty_list_of_nonblank_strings(criteria):
    with pytest.raises(ValueError):
        validate_verdict(_raw(), criteria, _A, _B)


def test_identical_answers_cannot_receive_contradictory_item_grades():
    raw = {
        "A": _checks("pass", "fail", quote="same"),
        "B": _checks("fail", "pass", quote="answer"),
    }
    with pytest.raises(ValueError):
        validate_verdict(raw, _CRITERIA, "same answer", "same answer")
    raw["B"] = _checks("pass", "fail", quote="answer")
    assert validate_verdict(raw, _CRITERIA, "same answer", "same answer")


def test_uncertainty_about_one_identical_answer_does_not_become_a_failure():
    raw = {"A": _checks("pass", quote="same"), "B": _checks("uncertain", quote="")}
    both = validate_verdict(raw, ["Explain"], "same", "same")
    assert reconcile(both, both) == ("uncertain", None)


@pytest.mark.parametrize(
    ("a", "b", "scores"),
    [
        (("pass", "pass"), ("pass", "pass"), (True, True)),
        (("fail", "fail"), ("fail", "fail"), (False, False)),
        (("pass", "fail"), ("pass", "pass"), (False, True)),
        (("pass", "pass"), ("fail", "pass"), (True, False)),
    ],
)
def test_scores_require_all_criteria_for_each_answer_independently(a, b, scores):
    forward = {"A": _checks(*a, quote="café"), "B": _checks(*b, quote="歇业")}
    reverse = {"A": _checks(*b, quote="重试"), "B": _checks(*a, quote="later")}
    reverse["B"][0]["reason"] = "Another valid explanation"
    left = validate_verdict(forward, _CRITERIA, _A, _B)
    right = validate_verdict(reverse, _CRITERIA, _B, _A)
    assert reconcile(left, right) == ("scored", scores)


def test_changed_item_grades_are_not_hidden_by_matching_final_scores():
    raw = _raw()
    reverse = {"A": _checks("fail", "pass", quote="店铺"), "B": raw["A"]}
    first = validate_verdict(raw, _CRITERIA, _A, _B)
    second = validate_verdict(reverse, _CRITERIA, _B, _A)
    assert reconcile(first, second) == ("disagreement", None)


@pytest.mark.parametrize("side", ["A", "B"])
def test_any_uncertainty_takes_priority_over_disagreement(side):
    raw = _raw()
    reverse = {
        "A": _checks("fail", "pass", quote="店铺"),
        "B": _checks("fail", "pass", quote="later"),
    }
    reverse[side][1]["verdict"] = "uncertain"
    first = validate_verdict(raw, _CRITERIA, _A, _B)
    second = validate_verdict(reverse, _CRITERIA, _B, _A)
    assert reconcile(first, second) == ("uncertain", None)
    assert reconcile(second, first) == ("uncertain", None)


def test_reconciliation_never_silently_truncates_missing_checks():
    raw = _raw()
    first = validate_verdict(raw, _CRITERIA, _A, _B)
    second = validate_verdict({"A": raw["B"], "B": raw["A"]}, _CRITERIA, _B, _A)
    second.B.pop()
    with pytest.raises(ValueError):
        reconcile(first, second)
    second.A.pop()
    with pytest.raises(ValueError):
        reconcile(first, second)
