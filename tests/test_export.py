"""The standalone page must preserve verified scores without copying raw evidence."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8.cli import app
from skillabl8.export import export_html
from skillabl8.store import Report

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolate_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "private-runs"))


def _payload(page: str) -> dict:
    match = re.search(
        r"""<script\b[^>]*\bid=["']data["'][^>]*>(.*?)</script\s*>""", page, re.I | re.S
    )
    assert match
    return json.loads(match[1])


def test_compare_html_is_standalone_and_preserves_json_stdout(tmp_path: Path):
    destination = tmp_path / "out" / "comparison.html"
    result = runner.invoke(app, ["demo", "--compare", "--html", str(destination), "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    page = destination.read_text(encoding="utf-8")
    public = _payload(page)
    assert len(public["models"]) == 3
    for key in ("id", "status", "models", "summaries", "metrics"):
        assert public[key] == report[key]
    assert not {"evidence", "errors", "suite", "trials"}.intersection(public)
    assert "Demo · synthetic" in page
    assert "decisions" not in public and "upgrade" not in public
    for private in ("private-runs", "two card payments settled", "FIN-4", "BILLING"):
        assert private not in page
    assert not re.search(
        r"""<(?:script|link|img)\b[^>]*\b(?:src|href)\s*=\s*["'](?!data:|#)""", page, re.I
    )
    assert "@import" not in page and "fetch(" not in page


@pytest.fixture
def demo() -> Report:
    result = runner.invoke(app, ["demo", "--json"])
    assert result.exit_code == 0, result.output
    return Report.model_validate_json(result.stdout)


def test_report_reopens_verified_run_and_never_overwrites(demo: Report, tmp_path: Path):
    target = tmp_path / "result.html"
    args = ["report", demo.id, "--html", str(target)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert _payload(target.read_text(encoding="utf-8"))["id"] == demo.id
    target.write_text("user content", encoding="utf-8")
    assert runner.invoke(app, args).exit_code == 2
    assert target.read_text(encoding="utf-8") == "user content"


def test_model_name_cannot_close_the_json_script(demo: Report, tmp_path: Path):
    name = 'trial</script><div id="unexpected">text</div>'
    demo.models = [name]
    demo.summaries[name] = demo.summaries.pop("fixture")
    demo.metrics[name] = demo.metrics.pop("fixture")
    demo.errors = ["private error message"]
    page = export_html(demo, tmp_path / "model.html").read_text(encoding="utf-8")
    assert "private error message" not in page
    assert _payload(page)["models"] == [name]
    assert name in _payload(page)["summaries"]


@pytest.mark.parametrize("purpose", ["try", "audit", "upgrade"])
def test_export_includes_only_shareable_decision_fields(demo: Report, tmp_path: Path, purpose: str):
    model = 'new</script><div id="injected">model</div>'
    models = ["old", model] if purpose == "upgrade" else [model]
    decision = {
        "action": "skip" if purpose == "try" else "review",
        "reason": "No reliable gain observed.",
        "effect": "inconclusive",
        "target_delta": 0.0,
        "tokens_delta": None,
        "latency_delta_ms": -24.5,
        "verified_reads": 3,
        "unknown_reads": 2,
        "not_observed_reads": 1,
        "confidence": "low",
        "evidence_basis": "objective",
        "partial_reads": 0,
        "model_delivery": "unknown",
        "target_pairs": 6,
    }
    decisions = {model: decision}
    upgrade = None
    if purpose == "upgrade":
        decisions["old"] = {
            **decision,
            "action": "keep",
            "effect": "beneficial",
            "target_delta": 0.25,
            "reason": "Observed gains.",
        }
        upgrade = {
            "from_model": "old",
            "to_model": model,
            "change": -0.25,
            "action": "review",
            "reason": "Retest before changing installed skills.",
        }
    report = Report.model_validate(
        {
            **demo.model_dump(),
            "agent": "codex",
            "purpose": purpose,
            "candidate_ref": "github:private-org/private-source" if purpose == "try" else None,
            "models": models,
            "summaries": {m: demo.summaries["fixture"] for m in models},
            "metrics": {m: demo.metrics["fixture"] for m in models},
            "decisions": decisions,
            "upgrade": upgrade,
            "errors": ["private-log"],
        }
    )
    page = export_html(report, tmp_path / f"{purpose}.html").read_text()
    public = _payload(page)
    assert public["purpose"] == purpose
    assert public["decisions"] == decisions
    assert public["upgrade"] == upgrade
    assert not {"assessments", "evidence", "errors", "trials", "suite"}.intersection(public)
    assert "candidate_ref" not in public
    assert not any(value in page for value in ["private-log", "private-runs", "private-source"])
    assert model not in page and ".innerHTML" not in page


def test_report_rejects_changed_evidence_before_writing(demo: Report, tmp_path: Path):
    target = tmp_path / "invalid.html"
    demo.evidence.write_bytes(demo.evidence.read_bytes().replace(b'"answer":"42"', b'"answer":"0"'))
    result = runner.invoke(app, ["report", demo.id, "--html", str(target), "--json"])
    assert result.exit_code == 2 and not result.stdout
    assert not target.exists()
