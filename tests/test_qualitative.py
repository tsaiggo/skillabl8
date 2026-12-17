"""Properties of the public review cases that matter for a paired experiment."""

import re
from dataclasses import FrozenInstanceError

import pytest

from skillabl8 import qualitative as cases
from skillabl8.judge_provider import encode_payload


def test_public_cases_are_repeatable_composable_and_blind():
    ids, prompts = set(), set()
    for pack in (cases.writing, cases.humanizing, cases.frontend):
        items = pack()
        assert isinstance(items, tuple) and items and items == pack()
        for case in items:
            assert isinstance(case, cases.Case)
            assert re.fullmatch(r"[a-z][a-z0-9-]{1,30}", case.id)
            assert case.id not in ids
            ids.add(case.id)
            prompt = " ".join(case.prompt.casefold().split())
            assert prompt and prompt not in prompts
            prompts.add(prompt)
            assert isinstance(case.criteria, tuple)
            assert 2 <= len(case.criteria) <= 32
            assert len(set(case.criteria)) == len(case.criteria)
            assert all(c.strip() and c.casefold() not in prompt for c in case.criteria)
            assert not re.search(
                r"\b(?:unslop|humanizer|taste|skillabl8|baseline|rubric|evaluator)\b",
                " ".join((case.prompt, *case.criteria)),
                re.I,
            )
            with pytest.raises(FrozenInstanceError):
                case.__setattr__("prompt", "changed")


def test_text_review_criteria_fit_the_existing_blind_judge():
    for case in cases.writing() + cases.humanizing():
        payload = {
            "prompt": case.prompt,
            "files": {},
            "criteria": list(case.criteria),
            "A": "One answer.",
            "B": "Another answer.",
        }
        assert encode_payload(payload)


def test_writing_covers_different_audiences_and_verbatim_controls():
    targets = [case for case in cases.writing() if not case.control]
    controls = [case for case in cases.writing() if case.control]
    assert len(targets) == 6 and len(controls) == 2
    for case in targets:
        assert "\n\n" in case.prompt
        assert len(case.criteria) >= 3
    for case in controls:
        assert "exactly" in case.prompt.lower()
        assert any("verbatim" in c.lower() for c in case.criteria)


def test_humanizing_adds_new_source_material_without_changing_controls():
    extra = cases.humanizing()
    assert len(extra) == 2 and all(not c.control for c in extra)
    sources = [case.prompt.split("\n\n", 1)[1] for case in cases.writing() + extra]
    assert len(set(sources)) == len(sources)


def test_frontend_requests_renderable_pages_and_requires_screenshot_evidence():
    items = cases.frontend()
    assert len([c for c in items if not c.control]) >= 3
    assert len([c for c in items if c.control]) == 1
    for item in items:
        assert item.modality == "visual"
        assert item.viewports == ((390, 844), (1440, 900))
        assert "HTML" in item.prompt
        assert "390" in item.prompt and "1440" in item.prompt
        assert any("screenshot" in c.lower() for c in item.criteria)
        assert all(
            "http://" not in s and "https://" not in s for s in (item.prompt, *item.criteria)
        )
