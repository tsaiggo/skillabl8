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


def test_report_rejects_changed_evidence_before_writing(demo: Report, tmp_path: Path):
    target = tmp_path / "invalid.html"
    demo.evidence.write_bytes(demo.evidence.read_bytes().replace(b'"answer":"42"', b'"answer":"0"'))
    result = runner.invoke(app, ["report", demo.id, "--html", str(target), "--json"])
    assert result.exit_code == 2 and not result.stdout
    assert not target.exists()
