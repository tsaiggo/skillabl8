"""User-facing evidence for shared benchmarks stays separate from author examples."""

import json
import re
from pathlib import Path

import pytest
from test_author_flow import Harness, call, make, run
from test_judge_flow import verdict

from skillabl8 import cli, judge_provider
from skillabl8.export import export_html
from skillabl8.store import Report


@pytest.fixture
def writer(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("COLUMNS", "100")
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", Harness)
    skill, _ = make(tmp_path, description="Rewrite prose for clarity.")
    return skill


def _payload(page: str) -> dict:
    match = re.search(r'<script id="data" type="application/json">(.*?)</script>', page)
    assert match
    return json.loads(match[1])


def test_scan_lists_writing_and_frontend_benchmarks(writer: Path):
    scan = call("scan", writer)
    assert "writing, editing" in scan and "--benchmark writing" in scan
    (writer / "SKILL.md").write_text(
        "---\nname: writer\ndescription: Design responsive landing pages.\n---\n"
    )
    scan = call("scan", writer)
    assert "frontend, visual-design, responsive" in scan
    assert "--benchmark frontend" in scan
    plan = call("audit", writer, "--benchmark", "auto")
    assert "frontend" in plan and "--save-plan" in plan
    (writer / "SKILL.md").write_text(
        "---\nname: writer\ndescription: Humanize AI-generated writing. Design landing pages.\n---\n"
    )
    scan = call("scan", writer)
    assert "writing, humanizing, frontend" in scan and "--benchmark auto" in scan


def test_specialization_does_not_invent_extra_controls(writer):
    (writer / "SKILL.md").write_text(
        "---\nname: writer\ndescription: Humanize AI-generated writing.\n---\n"
    )
    text = call("try", writer, "--benchmark", "auto", "-m", "subject", "--run")
    assert "writing, humanizing" in text and "No controls in this pack" in text
    assert text.count("2 pending") == 2  # Shared controls and additional editing tasks.


def test_qualitative_only_shows_review_options_and_no_automatic_chart(
    writer, tmp_path, monkeypatch
):
    class PartialEvidence(Harness):
        async def run(self, base, task, model):
            reply = await super().run(base, task, model)
            if reply.skill_read == "verified" and task.id.endswith(("-transcript", "-proof")):
                reply.skill_read = "unknown" if task.id.endswith("-proof") else "not_observed"
                reply.skill_read_evidence = None
            return reply

    monkeypatch.setattr(cli, "Codex", PartialEvidence)
    item = run("try", writer, "--benchmark", "writing", "-m", "subject", "--run")["skills"][0]
    rid = item["run_id"]
    html = tmp_path / "results.html"
    text = call("report", rid, "--details", "--html", html)
    info = item["benchmark"]
    assert f"{info['qualitative']} tasks" in text
    assert "writing" in text and info["checksum"][:12] in text
    assert "Targets" in text and "Controls" in text and "pending" in text
    assert "REVIEW" in text and "Pass rate" not in text and "All tasks" not in text
    assert f"skillabl8 judge {rid} -m MODEL" in text and "--review-out" in text
    page = html.read_text()
    data = _payload(page)
    assert "author" not in data
    assert data["benchmark"]["packs"] == info["packs"]
    assert data["benchmark"]["checksum"] == info["checksum"]
    result = data["benchmark"]["models"]["subject"][info["packs"][0]]
    assert result["targets"]["pending"] and result["controls"]["pending"]
    assert result["targets"]["enabled"] is None and "per_task" not in str(result)
    assert text.count("Process reads") == 2 and "6 verified" in text
    assert "1 not observed" in text and "1 unknown" in text
    assert result["targets"]["reads"] == {"verified": 6, "unknown": 0, "not_observed": 0}
    assert result["controls"]["reads"] == {"verified": 0, "unknown": 1, "not_observed": 1}
    assert "private-" not in text + page and "camera repair" not in text + page
    assert str(tmp_path) not in page


def test_judge_summary_without_authors_and_automatic_scope(writer, tmp_path, monkeypatch):
    (writer / "SKILL.md").write_text(
        "---\nname: writer\ndescription: Convert CSV to JSON. Rewrite prose.\n---\n"
    )
    item = run("try", writer, "--benchmark", "auto", "-m", "subject", "--run")["skills"][0]
    rid = item["run_id"]
    grades = tmp_path / "judge.json"
    html = tmp_path / "results.html"
    monkeypatch.setattr(
        judge_provider, "evaluate", lambda model, payload, **kw: (model, verdict(payload))
    )
    run("judge", rid, "-m", "grader", "--run", "-o", grades)
    text = call("report", rid, "--judge-in", grades, "--html", html)
    page = html.read_text()
    data = _payload(page)
    assert "LLM Judge" in text and "grader" in text and "Author" not in text
    assert "Automatic tasks" in text and "All tasks" not in text
    assert "private-" not in text + page and "author" not in data
    assert data["judge"]["model"] == "grader"
    benchmark = data["benchmark"]
    assert benchmark["version"] == 1
    packs = benchmark["models"]["subject"]
    assert packs["csv"]["targets"]["scored"] and packs["writing"]["targets"]["judged"]
    assert "reads" not in packs["csv"]["targets"]
    assert packs["writing"]["targets"]["reads"]["verified"] == 6
    assert data["summaries"]["subject"]["tasks"] == benchmark["automatic"]


def test_author_and_benchmark_review_hints_are_shown_once(writer, tmp_path):
    args = ["audit", writer, "--benchmark", "writing", "--author-evals", "-m", "subject", "--run"]
    text = call(*args)
    assert text.count("--review-out") == text.count("skillabl8 judge") == 1
    assert "writing, editing" in text and "Author" in text and "REVIEW" in text
    sheet = tmp_path / "review.json"
    call("report", "--review-out", sheet)
    data = json.loads(sheet.read_text())
    for pair in data["pairs"]:
        for side in ("A", "B"):
            pair[side]["passed"] = pair[side]["answer"] == "private-good"
    sheet.write_text(json.dumps(data))
    text = call("report", "--review-in", sheet)
    assert "human" in text and "100.0%" in text and "REVIEW" in text
    assert "private-" not in text and "--review-out" not in text and "All tasks" not in text


def test_html_never_parses_pack_ids_as_markup(writer, tmp_path):
    run("try", writer, "--benchmark", "writing", "-m", "subject", "--run")
    report = Report.model_validate(run("report"))
    assert report.benchmark
    slug = '</script><img src=x onerror="alert(1)">'
    pack = report.benchmark.packs[0]
    report.benchmark.packs[0] = slug
    results = report.benchmark_results["subject"]
    results[slug] = results.pop(pack)
    page = export_html(report, tmp_path / "safe.html").read_text()
    assert slug not in page and ".innerHTML" not in page
    assert slug in _payload(page)["benchmark"]["models"]["subject"]
