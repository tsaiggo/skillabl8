"""Capability tags describe declared intent. They never authorize a run."""

import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from skillabl8.capabilities import CAPABILITIES, classify
from skillabl8.generate import generate
from skillabl8.skills import Skill, resolve_skill


def package(tmp_path: Path, description: str, body: str = "") -> Skill:
    manifest = tmp_path / "SKILL.md"
    manifest.write_text(
        "---\nname: frontend-writing\ndescription: "
        + json.dumps(description, ensure_ascii=False)
        + f"\n---\n{body}\n",
        encoding="utf-8",
    )
    return resolve_skill(str(tmp_path), [])


def test_public_catalog_is_read_only():
    assert all(item.description.strip() for item in CAPABILITIES.values())
    with pytest.raises(TypeError):
        CAPABILITIES["new"] = CAPABILITIES["csv"]  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        CAPABILITIES["csv"].description = "new"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("purpose", "expected"),
    [
        ("Write release notes and articles.", ["writing"]),
        ("Improve writing.", ["writing"]),
        ("Rewrite these release notes.", ["writing", "editing"]),
        ("Rewrite release notes for Android apps.", ["writing", "editing"]),
        ("Rewrite prose for clarity.", ["writing", "editing"]),
        ("润色文章，保持原意。", ["writing", "editing"]),
        ("Remove signs of AI-generated writing from text.", ["writing", "editing", "humanizing"]),
        ("Rewrite AI-generated prose to sound natural.", ["writing", "editing", "humanizing"]),
        (
            "Remove AI writing patterns from prose. Rewrite AI-generated text to sound human.",
            ["writing", "editing", "humanizing"],
        ),
        ("改写文案，去掉 AI 味。", ["writing", "editing", "humanizing"]),
        ("润色文本，去除 AI 风格。", ["writing", "editing", "humanizing"]),
        ("Rewrite prose to remove AI patterns.", ["writing", "editing", "humanizing"]),
        ("去掉文章中的 AI 味。", ["writing", "editing", "humanizing"]),
        ("Humanize AI-generated text.", ["writing", "editing", "humanizing"]),
        (
            "Anti-slop frontend skill for landing pages, portfolios and redesigns.",
            ["frontend", "visual-design"],
        ),
        ("Design responsive landing pages.", ["frontend", "visual-design", "responsive"]),
        ("Design polished, responsive websites.", ["frontend", "visual-design", "responsive"]),
        ("Build responsive web interfaces without external libraries.", ["frontend", "responsive"]),
        ("Build web interfaces. Provide responsive customer service.", ["frontend"]),
        ("Write articles about frontend design.", ["writing"]),
        ("设计无 AI 味的网页。", ["frontend", "visual-design"]),
        ("网页设计，去掉 AI 味。", ["frontend", "visual-design"]),
        ("设计响应式网页，撰写文案。", ["writing", "frontend", "visual-design", "responsive"]),
        ("Convert CSV to JSON.", ["csv"]),
        ("将 CSV 转成 JSON。", ["csv"]),
        ("Write property-based tests.", ["property", "test_design"]),
        ("编写单元测试。审查代码，重构代码。", ["test_design", "review", "refactor"]),
        ("Review Python code and refactor functions.", ["review", "refactor"]),
    ],
)
def test_multiple_labels_in_catalog_order(tmp_path: Path, purpose: str, expected: list[str]):
    skill = package(tmp_path, purpose, f"# {purpose}")
    assert classify(skill) == expected
    assert classify(skill) == expected


@pytest.mark.parametrize(
    "purpose",
    [
        "Never rewrite articles or design responsive sites.",
        "不要改写文章或设计响应式网页。",
        "Review motion code for responsive animations.",
        "Rewrite Python scripts to speed up frontend tests.",
        "Detect AI-generated text in articles. Do not edit text.",
        "Evaluate responsive support in browser tests.",
        "Refactor JavaScript code.",
        "Translate articles about code review.",
        "Teach responsive customer service.",
        "Remove AI patterns from illustrations.",
        "Build UI screens for native iOS apps.",
        "Explain how to rewrite articles.",
        "Convert CSV to JSONL.",
    ],
)
def test_ignore_incidental_mentions_and_incompatible_contracts(tmp_path: Path, purpose: str):
    assert classify(package(tmp_path, purpose)) == []


def test_use_title_but_not_names_examples_assets_or_later_headings(tmp_path: Path):
    skill = package(
        tmp_path, "Help maintainers.", "# Edit prose\n\nDesign responsive web pages.\n# Code review"
    )
    assert classify(skill) == ["writing", "editing"]
    skill = package(tmp_path, "Help maintainers.", "~~~text\n# Code review\n~~~")
    assert classify(skill) == []


def test_tool_dependency_and_incompatible_csv_examples_still_block_generation(tmp_path: Path):
    skill = package(tmp_path, "Design responsive web pages.", "# Layout\nRequires Playwright.")
    assert classify(skill) == ["frontend", "visual-design", "responsive"]
    assert generate(skill, independent=True).source == "unsupported"
    skill = package(tmp_path, "Convert CSV to JSON.", 'Input: a\\n1\nOutput: [{"a": 1}]')
    assert classify(skill) == []
    assert generate(skill, independent=True).source == "needs_suite"


def test_unavailable_manifest_does_not_claim_a_match(tmp_path: Path):
    skill = package(tmp_path, "Rewrite prose.")
    (tmp_path / "SKILL.md").unlink()
    assert classify(skill) == []
