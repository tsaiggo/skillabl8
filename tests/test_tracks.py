"""Tests for the 6-track Agent Skill evaluation taxonomy."""

from __future__ import annotations

from pathlib import Path

import pytest

from skillabl8 import benchmarks
from skillabl8.capabilities import TRACKS, classify_tracks, track_catalog
from skillabl8.skills import Skill, resolve_skill


def _skill(root: Path, name: str, description: str, body: str = "# Guide\nDetails.") -> Skill:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return resolve_skill(str(folder), [])


@pytest.mark.parametrize(
    ("name", "description", "body", "expected_primary"),
    [
        (
            "vercel-react-best-practices",
            "React and Next.js performance optimization guidelines from Vercel Engineering.",
            "# Waterfalls\nAvoid sequential awaits.",
            "knowledge",
        ),
        (
            "supabase-postgres-best-practices",
            "Postgres performance optimization and best practices from Supabase.",
            "# Indexes\nUse partial indexes.",
            "knowledge",
        ),
        (
            "animation-vocabulary",
            "Reverse-lookup glossary for web animation effects. For naming an effect, not designing or building one.",
            "# Terms\nRubber-banding.",
            "knowledge",
        ),
        (
            "systematic-debugging",
            "Use when encountering any bug, test failure, or unexpected behavior, before proposing fixes.",
            "# Steps\nReproduce first.",
            "workflow",
        ),
        (
            "test-driven-development",
            "Use when implementing any feature or bugfix, before writing implementation code.",
            "# Red Green Refactor\nWrite a failing test first.",
            "workflow",
        ),
        (
            "frontend-design",
            "Create distinctive, production-grade frontend interfaces with high design quality.",
            "# Visual Craft\nAvoid generic AI aesthetics.",
            "visual",
        ),
        (
            "diagram-design",
            "Create branded architecture, flowchart, sequence, and ER diagrams as HTML/SVG.",
            "# Layout\nKeep hierarchy crisp.",
            "visual",
        ),
        (
            "unslop",
            "Remove AI writing patterns from prose using audit detection or a two-pass rewrite flow.",
            "# De-slop\nPreserve facts and tone.",
            "prose",
        ),
        (
            "baoyu-url-to-markdown",
            "Fetch any URL and convert to markdown using Chrome CDP.",
            "# CDP\nLaunch browser.",
            "tooling",
        ),
        (
            "notion-api",
            "Comprehensive instructions for interacting with the Notion API via REST calls.",
            "# Auth\nPass bearer token.",
            "tooling",
        ),
        (
            "find-skills",
            "Helps users discover and install agent skills when they ask 'find a skill for X'.",
            "# Discovery\nSearch registry.",
            "meta",
        ),
        (
            "ticket-code",
            "Route support tickets to the internal queue code.",
            "late parcel -> SHP-2\nduplicate charge -> FIN-4\n",
            "meta",
        ),
    ],
)
def test_classify_tracks_covers_all_six_primary_tracks(
    tmp_path: Path, name: str, description: str, body: str, expected_primary: str
) -> None:
    skill = _skill(tmp_path, name, description, body)
    primary, all_tracks = classify_tracks(skill)
    assert primary == expected_primary
    assert all_tracks[0] == primary
    assert set(all_tracks).issubset(TRACKS)


def test_secondary_tracks_preserved_when_visual_skill_mentions_external_tools(
    tmp_path: Path,
) -> None:
    skill = _skill(
        tmp_path,
        "design-taste-frontend",
        "Anti-slop frontend skill for landing pages, portfolios, and redesigns.",
        "# Tools\nOptionally invoke an MCP server or CLI plugin.\n",
    )
    primary, tracks = classify_tracks(skill)
    assert primary == "visual"
    assert "tooling" in tracks


def test_benchmark_catalog_exposes_six_tracks_and_pack_assignments() -> None:
    cat = benchmarks.catalog()
    assert len(cat["tracks"]) == 6
    assert {t["id"] for t in cat["tracks"]} == set(TRACKS)
    assert len(track_catalog()) == 6
    by_id = {b["id"]: b for b in cat["benchmarks"]}
    assert by_id["csv"]["track"] == "knowledge"
    assert by_id["refactor"]["track"] == "workflow"
    assert by_id["writing"]["track"] == "prose"
    assert by_id["frontend"]["track"] == "visual"


def test_cli_scan_audit_track_filter_and_demo_workbench(tmp_path: Path) -> None:
    import json

    from typer.testing import CliRunner

    from skillabl8 import cli
    from skillabl8.store import Store
    from skillabl8.synthesize import extract_brief_local, stage2_prompt
    from skillabl8.workbench import build_snapshot

    runner = CliRunner()
    skills_dir = tmp_path / "skills"
    s_vis = _skill(
        skills_dir,
        "frontend-design",
        "Create distinctive frontend interfaces with high design quality.",
    )
    _skill(
        skills_dir,
        "vercel-react-best-practices",
        "React and Next.js performance optimization guidelines.",
    )
    _skill(
        skills_dir,
        "unslop",
        "Remove AI writing patterns from prose while preserving facts.",
    )

    # Track-aware universal synthesis prompt includes track guidance.
    brief = extract_brief_local(s_vis)
    assert brief.track == "visual"
    assert brief.modality == "visual"
    assert "TRACK (Visual & Aesthetic)" in stage2_prompt(brief, targets=3, controls=2, seed=1)

    # `scan --track visual --json` filters strictly to visual skills.
    scan_res = runner.invoke(cli.app, ["scan", str(skills_dir), "--track", "visual", "--json"])
    assert scan_res.exit_code == 0, scan_res.output
    scan_data = json.loads(scan_res.stdout)
    assert [s["name"] for s in scan_data["skills"]] == ["frontend-design"]
    assert scan_data["skills"][0]["track"] == "visual"

    # `audit --track prose --json` filters cleanly.
    audit_res = runner.invoke(cli.app, ["audit", str(skills_dir), "--track", "prose", "--json"])
    assert audit_res.exit_code == 0, audit_res.output
    audit_data = json.loads(audit_res.stdout)
    assert [s["name"] for s in audit_data["skills"]] == ["unslop"]
    assert audit_data["skills"][0]["track"] == "prose"

    # Invalid --track exits with code 2.
    bad = runner.invoke(cli.app, ["scan", str(skills_dir), "--track", "unknown"])
    assert bad.exit_code == 2

    # `demo --workbench --html` populates all 6 tracks + v1->v2 comparison + exports static HTML!
    data_dir = tmp_path / "data"
    site = tmp_path / "wb_site.html"
    wb_res = runner.invoke(
        cli.app,
        ["demo", "--workbench", "--data-dir", str(data_dir), "--html", str(site), "--json"],
    )
    assert wb_res.exit_code == 0, wb_res.output
    wb_data = json.loads(wb_res.stdout)
    assert wb_data["tracks"] == 6
    assert len(wb_data["runs"]) == 7
    assert site.is_file()

    snap = build_snapshot(Store(data_dir), include_environment=False)
    assert len(snap["tracks"]) == 6  # type: ignore[arg-type]
    track_counts = {t["id"]: t["skills_count"] for t in snap["track_summary"]}  # type: ignore[attr-defined]
    assert track_counts == {
        "knowledge": 1,
        "workflow": 1,
        "visual": 1,
        "prose": 1,
        "tooling": 1,
        "meta": 1,
    }
    assert len(snap["compare_candidates"]) == 1  # type: ignore[arg-type]
    html_text = site.read_text(encoding="utf-8")
    assert "react-best-practices" in html_text
    assert "agent-browser" in html_text
    assert "track-strip" in html_text
    assert "Simulated react-best-practices evaluation case" not in html_text  # privacy check!
