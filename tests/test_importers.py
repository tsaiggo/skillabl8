"""Tests for external benchmark importers (SkillsBench, Tessl, JSONL) and provenance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skillabl8.audit import prepare_try
from skillabl8.importers import import_suite
from skillabl8.skills import resolve_skill
from skillabl8.suite import load_suite


def _make_skill(root: Path, name: str = "helper") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Process structured text tasks.\n---\n# Guide\nBe accurate.\n",
        encoding="utf-8",
    )
    return d


def test_import_skillsbench_directory_auto_detected(tmp_path: Path) -> None:
    sb = tmp_path / "skillsbench-pack"
    t1 = sb / "parse-invoice"
    (t1 / "files").mkdir(parents=True)
    (t1 / "instruction.md").write_text(
        "Extract the total amount from invoice.txt and return only the number.", encoding="utf-8"
    )
    (t1 / "files" / "invoice.txt").write_text("Total: 420.50", encoding="utf-8")
    (t1 / "task.toml").write_text('expected_answer = "420.50"\n', encoding="utf-8")

    t2 = sb / "write-summary"
    t2.mkdir(parents=True)
    (t2 / "instruction.md").write_text(
        "Summarize the release notes for end users.", encoding="utf-8"
    )
    (t2 / "metadata.json").write_text(
        json.dumps({"criteria": ["Mentions breaking changes", "Uses clear plain language"]}),
        encoding="utf-8",
    )

    t3 = sb / "control-id"
    t3.mkdir(parents=True)
    (t3 / "instruction.md").write_text("Return exact ID: [REF-7]", encoding="utf-8")
    (t3 / "task.toml").write_text('kind = "control"\nexpected_answer = "REF-7"\n', encoding="utf-8")

    out = tmp_path / "sb.json"
    suite, summary = import_suite(sb, output=out)
    assert summary["format"] == "skillsbench"
    assert summary["mode"] == "saved"
    assert summary["tasks"] == 3
    assert summary["targets"] == 2
    assert summary["controls"] == 1
    assert summary["qualitative"] == 1
    assert (out.stat().st_mode & 0o777) == 0o600

    loaded = load_suite(out)
    assert loaded.external is not None
    assert loaded.external.format == "skillsbench"
    assert loaded.external.source_name == "skillsbench-pack"
    assert any(t.files == {"invoice.txt": "Total: 420.50"} for t in loaded.tasks)


def test_import_tessl_evals_and_visual_modality(tmp_path: Path) -> None:
    tessl_dir = tmp_path / "tessl-pack"
    tessl_dir.mkdir()
    (tessl_dir / "evals.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": "hero-page",
                        "prompt": "Build a self-contained HTML pricing card.",
                        "modality": "visual",
                        "assertions": [
                            {"description": "Clear visual hierarchy between tiers"},
                            {"description": "No horizontal overflow on mobile"},
                        ],
                    },
                    {
                        "id": "ctrl-extract",
                        "control": True,
                        "prompt": "Return only the plan name from: Tier=Pro",
                        "criteria": ["Returns Pro without extra HTML."],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    suite, summary = import_suite(tessl_dir, name="tessl-frontend")
    assert summary["format"] == "tessl"
    assert summary["mode"] == "preview"
    assert summary["visual"] == 1
    assert "visual" in summary["evaluators"]
    assert suite.external is not None
    assert suite.external.rubrics["tessl-hero-page"].modality == "visual"
    assert len(suite.external.rubrics["tessl-hero-page"].viewports) == 2
    assert suite.external.rubrics["tessl-ctrl-extract"].control is True
    assert suite.external.rubrics["tessl-ctrl-extract"].modality == "text"


def test_import_jsonl_dedup_tamper_and_try_integration(tmp_path: Path) -> None:
    jl = tmp_path / "bench.jsonl"
    lines = [
        json.dumps({"id": "q1", "input": "Convert 2+2", "expected": "4"}),
        json.dumps({"id": "q1-dup", "input": "Convert 2+2", "expected": "4"}),  # duplicate prompt
        json.dumps({"id": "bad-no-expect", "input": "Missing grader"}),  # skipped
        json.dumps({"id": "ctrl", "kind": "control", "prompt": "Say OK", "answer": "OK"}),
    ]
    jl.write_text("\n".join(lines) + "\n", encoding="utf-8")

    out = tmp_path / "imported.json"
    suite, summary = import_suite(jl, output=out)
    assert summary["format"] == "jsonl"
    assert summary["tasks"] == 2
    assert summary["skipped"] == 2

    # Tampering breaks checksum.
    raw = json.loads(out.read_text(encoding="utf-8"))
    raw["tasks"][0]["prompt"] = "Tampered prompt"
    bad = tmp_path / "tampered.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="Frozen"):
        load_suite(bad)

    # Integrates directly with `prepare_try`.
    skill = resolve_skill(str(_make_skill(tmp_path)), [])
    cand = prepare_try(skill, load_suite(out), None)
    assert cand.finding.status == "ready"
    assert cand.finding.source == "external"
    assert cand.finding.targets == 1
    assert cand.finding.controls == 1


def test_import_refuses_saving_inside_skill_dir(tmp_path: Path) -> None:
    skill_dir = _make_skill(tmp_path)
    jl = tmp_path / "one.jsonl"
    jl.write_text(json.dumps({"prompt": "Echo 1", "answer": "1"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outside all skill directories"):
        import_suite(jl, output=skill_dir / "suite.json")
