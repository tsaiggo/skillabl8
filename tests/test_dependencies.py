"""Structured dependency classification avoids prose false positives and supports opt-in."""

from __future__ import annotations

from pathlib import Path

from skillabl8.audit import prepare_try
from skillabl8.generate import detect_dependencies, generate
from skillabl8.skills import resolve_skill


def _make(tmp_path: Path, description: str, body: str) -> Path:
    d = tmp_path / "skill"
    d.mkdir(exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: sample\ndescription: {description}\n---\n{body}\n")
    return d


def test_prose_browser_mentions_do_not_falsely_block_frontend_skills(tmp_path: Path) -> None:
    d = _make(
        tmp_path,
        "Design responsive landing pages and modern web interfaces.",
        "Use clean CSS Grid. Avoid relying on browser default margins. Ensure cross-browser legibility.",
    )
    skill = resolve_skill(str(d), [])
    assert detect_dependencies(skill) == []
    cand = prepare_try(skill, None, None, benchmarks=["auto"])
    assert cand.finding.status == "ready"
    assert cand.finding.benchmark and cand.finding.benchmark.packs == ["frontend"]


def test_real_dependencies_are_tagged_blocked_by_default_and_overridable_with_opt_in(
    tmp_path: Path,
) -> None:
    d = _make(
        tmp_path,
        "Design responsive landing pages.",
        "Run scripts/check.py or open browser automation via playwright.",
    )
    skill = resolve_skill(str(d), [])
    deps = detect_dependencies(skill)
    assert "local_scripts" in deps and "browser_automation" in deps
    assert generate(skill).source == "unsupported"
    blocked = prepare_try(skill, None, None, benchmarks=["auto"])
    assert blocked.finding.status == "unsupported"
    assert blocked.finding.dependencies == deps

    opted_in = prepare_try(skill, None, None, benchmarks=["auto"], allow_external=True)
    assert opted_in.finding.status == "ready"
    assert opted_in.finding.dependencies == deps
    assert opted_in.finding.benchmark and opted_in.finding.benchmark.packs == ["frontend"]

    # Explicit-only policy must NEVER be overridden by allow_external.
    (d / "agents").mkdir()
    (d / "agents/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n")
    skill2 = resolve_skill(str(d), [])
    still_blocked = prepare_try(skill2, None, None, benchmarks=["auto"], allow_external=True)
    assert still_blocked.finding.status == "unsupported"
