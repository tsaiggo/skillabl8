"""Frozen author cases, blind grading and attribution through the CLI."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli
from skillabl8.agent import Completion
from skillabl8.suite import load_suite


def call(*args, code=0):
    response = CliRunner().invoke(cli.app, [*map(str, args)])
    assert response.exit_code == code, (response.stdout, response.stderr, response.exception)
    return response.stderr if code == 2 else response.stdout


def run(*args, code=0):
    return json.loads(call(*args, "--json", code=code))


def make(root, *, count=1, manual=True, description="Improve writing.", external=False):
    skill = root / "skills" / "writer"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: writer\ndescription: {description}\n---\nRewrite naturally.\n"
    )
    src = root / "evals" / "writer" / "natural" if external else skill / "evals"
    src.mkdir(parents=True)
    cases = [
        dict(
            id=i + 1,
            prompt=f"Rewrite private-prompt-{i}",
            expected_output="private-rubric",
            **(
                {"expectations": ["Do not invent names."]}
                if manual
                else {"expect": {"answer": "private-exact"}}
            ),
        )
        for i in range(count)
    ]
    path = src / "evals.json"
    path.write_text(json.dumps(dict(skill_name="writer", evals=cases)))
    return skill, path


class Harness:
    name = "codex"
    version = "author-stub"

    def __init__(self):
        self.calls = []

    async def check(self, base, skill, arm):
        assert (base / "work/.agents/skills/target/SKILL.md").exists() == (arm == "enabled")
        assert not list((base / "work").rglob("evals.json"))

    async def run(self, base, task, model):
        on = (base / "work/.agents/skills/target").exists()
        self.calls.append((task.id, model, on))
        correct = task.kind == "control" or on
        if task.kind == "author":
            correct = on if model != "negative" else not on
        success = (
            "private-good"
            if task.expect.manual
            else task.expect.answer or json.dumps(task.expect.json_equals)
        )
        return Completion(
            answer=success if correct else "private-wrong",
            skill_read="verified" if on else "unknown",
            skill_read_evidence="codex_cat" if on else None,
        )


@pytest.fixture
def harness(tmp_path, monkeypatch):
    agent = Harness()
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", lambda: agent)
    return agent


def test_discovered_not_billed_or_published(tmp_path, harness):
    skill, _ = make(tmp_path, count=3)
    for op in ("scan", "audit", "try"):
        data = run(op, skill)
        assert data["skills"][0]["author_evals"]["manual"] == 3
        assert "private-" not in str(data)
        if op != "scan":
            assert data["trials_per_model"] == 0
        assert "author" in call(op, skill).lower()
    call("try", skill, "--author-evals", "-m", "m", "--run", "--max-trials", 5, code=2)
    assert harness.calls == []


def test_manual_from_frozen_plan_through_blind_review(tmp_path, harness):
    skill, path = make(tmp_path, count=2, external=True)
    plan = tmp_path / "plan.json"
    data = run("audit", skill, "--author-evals", "--save-plan", plan)
    assert data["trials_per_model"] == 4
    assert plan.stat().st_mode & 0o777 == 0o600
    assert "private-rubric" in plan.read_text()
    path.unlink()
    item = run("audit", "--plan", plan, "--from", "old", "--to", "new", "--run")["skills"][0]
    assert item["status"] == "complete" and len(harness.calls) == 8
    assert item["author_results"]["old"]["pending_pairs"] == 2
    assert item["author_results"]["old"]["scored"]["baseline_rate"] is None
    assert item["decisions"]["new"]["action"] == item["upgrade"]["action"] == "review"
    review = tmp_path / "blind.json"
    rid = item["run_id"]
    info = run("report", rid, "--review-out", review)
    assert "private-" not in json.dumps(info)
    data = json.loads(review.read_text())
    assert len(data["pairs"]) == 4
    assert review.stat().st_mode & 0o777 == 0o600
    call("report", rid, "--review-in", review, code=2)
    for pair in data["pairs"]:
        for side in ("A", "B"):
            pair[side]["passed"] = pair[side]["answer"] == "private-good"
    review.write_text(json.dumps(data))
    html = tmp_path / "report.html"
    graded = run("report", rid, "--review-in", review, "--html", html)
    assert "private-" not in html.read_text() and "Author" in html.read_text()
    assert graded["author_results"]["old"]["pending_pairs"] == 0
    assert graded["author_results"]["new"]["scored"]["delta"] == 1
    assert graded["decisions"]["new"]["action"] == "review"
    assert run("report", rid) == info
    assert len(harness.calls) == 8


def test_all_author_wins_never_decide_or_become_control(tmp_path, harness):
    skill, path = make(tmp_path, count=8, manual=False)
    dest = tmp_path / "frozen.json"
    data = run("try", skill, "--author-evals", "--save-suite", dest)
    assert data["skills"][0]["author_evals"]["automatic"] == 8
    assert data["skills"][0]["source"] == "author"
    assert "private-" not in str(data)
    for op in ("audit", "try", "eval"):
        args = [] if op == "eval" else ["--run"]
        result = run(op, skill, "-s", dest, "-m", "m", *args)
        item = result if op == "eval" else result["skills"][0]
        assert item["assessments"]["m"]["targets"]["tasks"] == 0
        assert item["assessments"]["m"]["controls"] is None
        author = item["author_results"]["m"]
        assert author["scored"]["task_wins"] == 8
        assert author["scored"]["p_value"] is None
        assert item["assessments"]["m"]["recommendation"] == "insufficient_evidence"
        if op != "eval":
            assert item["decisions"]["m"]["action"] == "review"
    assert "private-" not in call("report", "--details")


def test_mixed_evidence_and_model_upgrade(tmp_path, harness):
    skill, _ = make(tmp_path, count=7, manual=False, description="Convert CSV to JSON.")
    base = tmp_path / "independent.json"
    run("generate", skill, "--seed", 5, "--cases", 24, "-o", base)
    frozen = tmp_path / "mixed.json"
    run("try", skill, "-s", base, "--author-evals", "--save-suite", frozen)
    assert len(load_suite(frozen).tasks) == 31
    item = run(
        "audit",
        skill,
        "-s",
        frozen,
        "--from",
        "positive",
        "--to",
        "negative",
        "--max-trials",
        124,
        "--run",
    )["skills"][0]
    assert len(harness.calls) == 124
    for model in ("positive", "negative"):
        assert item["decisions"][model]["target_pairs"] == 22
        assert item["assessments"][model]["controls"]["tasks"] == 2
        assert item["assessments"][model]["decision_targets"]["tasks"] == 8
        assert item["decisions"][model]["action"] == "keep"
    assert item["author_results"]["negative"]["scored"]["delta"] == -1
    assert item["upgrade"]["change"] == 0
    assert run("report", item["run_id"])["summaries"]["negative"]["tasks"] == 24


@pytest.mark.parametrize("change", ["skill", "rubric", "kind", "remove", "expected", "prompt"])
def test_author_evidence_pinned_before_launch(tmp_path, harness, change):
    skill, path = make(tmp_path, manual=False)
    frozen = tmp_path / "frozen.json"
    run("try", skill, "--author-evals", "--save-suite", frozen)
    data = json.loads(frozen.read_text())
    t = data["tasks"][0]
    if change == "skill":
        path.write_text("{}")
    elif change == "rubric":
        data["author"]["cases"][t["id"]]["expected_output"] = "tampered-secret"
    elif change == "kind":
        t["kind"] = "target"
    elif change == "remove":
        del data["author"]
    elif change == "expected":
        t["expect"]["answer"] = "tampered-secret"
    else:
        t["prompt"] = "tampered-secret"
    frozen.write_text(json.dumps(data))
    for op in ("audit", "try", "eval"):
        error = call(op, skill, "--suite", frozen, "-m", "m", "--dry-run", code=2)
        assert "tampered-secret" not in error
    assert not harness.calls


def test_broken_and_missing_suites_do_not_trigger_fallback(tmp_path, harness):
    skill, path = make(tmp_path, description="Convert CSV to JSON.")
    for body in ("private-error", None):
        if body:
            path.write_text(body)
        else:
            path.unlink()
        error = call("try", skill, "--author-evals", "-m", "m", "--run", code=2)
        assert "private-" not in error
    assert not harness.calls


def test_declared_origin_hidden_in_private_suite_and_overlap_reported(tmp_path, harness):
    skill, path = make(tmp_path, count=2)
    data = json.loads(path.read_text())
    data["provenance"] = {
        "model": "OpenAI/astra-6.3-2026-10-12",
        "blinded_from": "private-brief",
        "kind": "synthetic",
    }
    data["evals"][0]["split"] = "tune"
    data["evals"][1]["split"] = "holdout"
    path.write_text(json.dumps(data))
    frozen = tmp_path / "cases.json"
    summary = run("try", skill, "--author-evals", "--save-suite", frozen, "-m", "ASTRA_6.3")[
        "skills"
    ][0]
    assert summary["author_generator_overlaps"] == ["ASTRA_6.3"]
    assert summary["author_evals"]["generators_known"] == 2
    assert summary["author_evals"]["tune"] == summary["author_evals"]["holdout"] == 1
    assert "private-brief" in frozen.read_text() and "private-brief" not in str(summary)
    item = run("audit", skill, "--suite", frozen, "-m", "astra-6.3", "--run")["skills"][0]
    assert item["author_results"]["astra-6.3"]["generator_overlap"]
    assert "same model" in call("report", item["run_id"]).lower()


def test_renamed_author_case_cannot_be_counted_as_a_new_target(tmp_path, harness):
    skill, path = make(tmp_path, count=7, manual=False)
    rows = json.loads(path.read_text())["evals"]
    tasks: list[dict] = [
        dict(id=f"mine-{i}", prompt="  " + row["prompt"] + "!", expect=row["expect"])
        for i, row in enumerate(rows)
    ]
    tasks.append(dict(id="control", kind="control", prompt="Other task", expect={"answer": "ok"}))
    manual = tmp_path / "manual.json"
    manual.write_text(json.dumps({"version": 1, "tasks": tasks}))
    call("try", skill, "--suite", manual, "--author-evals", "-m", "a", "--run", code=2)
    assert not harness.calls
    existing = run("audit", skill, "--suite", manual, "-m", "a", "--run")["skills"][0]
    assert len(existing["task_evidence"]["replayed"]) == 7
    assert existing["decisions"]["a"]["action"] == "review"


def test_mixed_manual_pending_does_not_invalidate_real_independent_scores(tmp_path, harness):
    skill, path = make(tmp_path, count=2, description="Convert CSV to JSON.")
    data = json.loads(path.read_text())
    data["evals"][1] = {"id": "auto", "prompt": "Answer exactly", "expect": {"answer": "exact"}}
    path.write_text(json.dumps(data))
    independent = tmp_path / "cases.json"
    run("generate", skill, "--seed", 42, "-o", independent)
    item = run("try", skill, "--suite", independent, "--author-evals", "-m", "a", "--run")[
        "skills"
    ][0]
    author = item["author_results"]["a"]
    assert author["generator_overlap"] is None
    assert author["pending_pairs"] == 1 and author["scored"]["complete_pairs"] == 1
    assert author["scored"]["delta"] == 1 and author["scored"]["p_value"] is None
    assert item["decisions"]["a"]["action"] == "install"
    assert item["assessments"]["a"]["reads"]["verified"] == 10
    assert item["assessments"]["a"]["control_reads"]["verified"] == 2
    text = call("report", item["run_id"], "--details")
    assert "private-" not in text and "1 pending" in text and "Independent suite" in text


def test_private_output_only_after_trial_verification(tmp_path, harness):
    skill, _ = make(tmp_path)
    item = run("try", skill, "--author-evals", "-m", "m", "--run")["skills"][0]
    saved = run("report", item["run_id"])
    evidence = Path(saved["evidence"])
    evidence.write_text(evidence.read_text().replace("private-good", "private-new"))
    path = tmp_path / "never.json"
    error = call("report", item["run_id"], "--review-out", path, code=2)
    assert not path.exists() and "private-" not in error
