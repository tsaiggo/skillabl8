"""Installation, installed-skill and upgrade decisions use the same paired evidence."""

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import candidates, cli
from skillabl8.agent import Completion
from skillabl8.skills import resolve_skill

runner = CliRunner()


def run(*args, code=0):
    result = runner.invoke(cli.app, [*map(str, args), "--json"])
    assert result.exit_code == code, (result.output, result.exception)
    assert not result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def skill(tmp_path, monkeypatch):
    package = tmp_path / "candidate"
    package.mkdir()
    (package / "SKILL.md").write_text(
        "---\nname: csv-helper\ndescription: Convert CSV to JSON.\n---\nPrivate instructions.\n"
    )
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", lambda: pytest.fail("unexpected Codex launch"))
    return package


class Harness:
    name = "codex"
    version = "local-fixture"

    def __init__(self):
        self.locations = {}
        self.calls = []

    async def check(self, base, skill, arm):
        assert base not in self.locations
        self.locations[base] = arm
        assert (base / "work/.agents/skills/target/SKILL.md").exists() == (arm == "enabled")

    async def run(self, base, task, model):
        enabled = self.locations[base] == "enabled"
        self.calls.append((model, task.prompt, enabled))
        if model == "failed":
            raise TimeoutError
        correct = (
            task.kind == "control"
            or model == "tie"
            or enabled != (model in ("harm", "bad-controls"))
        )
        if model == "bad-controls" and task.kind == "control":
            correct = False
        if model == "smaller" and not enabled:
            # The new model already solves each target on one of its two attempts.
            correct = task.kind == "control" or self.calls.count((model, task.prompt, enabled)) == 1
        if model == "mixed" and task.kind == "control" and enabled:
            correct = False
        if model == "opposite":
            correct = (enabled or task.id == "c0") if task.kind == "control" else not enabled
        read = enabled and model != "unseen"
        answer = (task.expect.answer or json.dumps(task.expect.json_equals)) if correct else "x"
        if model == "temperature" and task.kind == "target":
            n = int(task.prompt.split("Input: ")[-1])
            # The enabled model follows the incorrect reference. Baseline is correct.
            answer = str(n * 2 + 32 if enabled else n * 9 // 5 + 32)
        return Completion(
            answer=answer,
            skill_read="verified" if read else "not_observed",
            skill_read_evidence="codex_cat" if read else None,
            input_tokens=120 if enabled else 100,
            output_tokens=None if model == "unseen" else 10 if enabled else 20,
        )


@pytest.fixture
def harness(skill, monkeypatch):
    fake = Harness()
    monkeypatch.setattr(cli, "Codex", lambda: fake)
    return fake


def test_trial_is_uninstalled_and_offline_until_explicit_run(skill, tmp_path):
    before = resolve_skill(str(skill), [])
    out = run("try", skill / "SKILL.md", "-m", "old")
    assert out["purpose"] == "try" and out["mode"] == "plan"
    assert out["planned_trials"] == 14 and not out["skills"][0]["decisions"]
    assert out["skills"][0]["skill_sha256"] == before.sha256
    assert "Private instructions" not in str(out)
    assert not (tmp_path / "records").exists()
    assert resolve_skill(str(skill), []) == before


@pytest.mark.parametrize(
    ("model", "try_action", "installed"),
    [
        ("gain", "install", "keep"),
        ("tie", "skip", "retire"),
        ("harm", "skip", "remove"),
        ("bad-controls", "review", "review"),
        ("unseen", "review", "review"),
        ("mixed", "review", "review"),
    ],
)
def test_same_evidence_different_questions(skill, harness, model, try_action, installed):
    for command, action in [("try", try_action), ("audit", installed)]:
        results = run(command, skill, "-m", model, "--run")
        item = results["skills"][0]
        decision = item["decisions"][model]
        assert results["purpose"] == command
        assert results["counts"] == {model: {action: 1}}
        assert decision["action"] == action
        assert decision["verified_reads"] == (0 if model == "unseen" else 6)
        assert decision["target_pairs"] == 6
        assert decision["tokens_delta"] == (None if model == "unseen" else 10)
        assert decision["latency_delta_ms"] is not None
        saved = run("report", item["run_id"])
        assert saved["decisions"] == item["decisions"] and saved["purpose"] == command
        assert saved["upgrade"] is None
        assert all(not p.exists() for p in harness.locations)
        assert "Private instructions" not in str(results)


@pytest.mark.parametrize(
    ("to", "action", "change"),
    [
        ("harm", "remove", -2),
        ("tie", "retire", -1),
        ("smaller", "keep", -0.5),
        ("other", "keep", 0),
        ("failed", "review", None),
    ],
)
def test_upgrade_paired_on_same_tasks_and_replayed(skill, harness, to, action, change):
    args = ["audit", skill, "--from", "gain", "--to", to, "--runs", "2"]
    plan = run(*args)
    assert plan["purpose"] == "upgrade" and plan["planned_trials"] == 56
    assert plan["models"] == ["gain", to] and not plan["counts"]
    assert not harness.calls and plan["skills"][0]["upgrade"] is None
    result = run(*args, "--run", code=int(to == "failed"))
    item = result["skills"][0]
    upgrade = item["upgrade"]
    assert upgrade["from_model"] == "gain" and upgrade["to_model"] == to
    assert upgrade["change"] == change and upgrade["action"] == action
    if to != "failed":
        assert sorted((q, a) for m, q, a in harness.calls if m == "gain") == sorted(
            (q, a) for m, q, a in harness.calls if m == to
        )
    stored = run("report", item["run_id"], code=int(to == "failed"))
    assert stored["upgrade"] == upgrade
    assert stored["purpose"] == "upgrade"
    assert run("history")[0]["purpose"] == "upgrade"


@pytest.mark.parametrize(
    ("flags", "fragment"),
    [
        (["--from", "a"], "--to"),
        (["--to", "b"], "--from"),
        (["--from", "a", "--to", "a"], "distinct"),
        (["--from", "a", "--to", "b", "--model", "c"], "--model"),
        (["--from", "a", "--to", "b", "--run", "--max-trials", "27"], "28"),
    ],
)
def test_invalid_upgrade_or_budget_never_launches(skill, flags, fragment):
    result = runner.invoke(cli.app, ["audit", str(skill), *flags])
    assert result.exit_code == 2 and fragment in result.stderr


def test_demo_never_recommends_an_action(skill):
    result = run("demo", "--compare")
    assert not result["decisions"] and result["upgrade"] is None


def test_try_suite_export_replay_and_pinning(skill, tmp_path, harness):
    suite = tmp_path / "review.json"
    args = ["try", str(skill), "-m", "gain"]
    plan = run(*args, "--save-suite", suite)
    item = plan["skills"][0]
    assert suite.stat().st_mode & 0o077 == 0 and not harness.locations
    assert len(json.loads(suite.read_bytes())["tasks"]) == 7
    assert runner.invoke(cli.app, [*args, "--save-suite", str(suite)]).exit_code == 2
    check = run(*args, "--suite", suite, "--sha256", item["skill_sha256"], "--dry-run")
    assert check["skills"][0]["suite_sha256"] == item["suite_sha256"]
    assert len(harness.locations) == 2 and not harness.calls
    (skill / "instructions.txt").write_text("changed")
    mismatch = runner.invoke(cli.app, [*args, "--sha256", item["skill_sha256"], "--run"])
    assert mismatch.exit_code == 2 and "hash" in mismatch.stderr.lower()
    assert not harness.calls


@pytest.mark.parametrize("filename", ["cases", "cases.yaml", "cases.json"])
def test_try_export_replays_exact_numbers_regardless_of_filename(skill, tmp_path, filename):
    source = tmp_path / "custom.json"
    source.write_text(
        json.dumps(
            {
                "version": 1,
                "tasks": [
                    {"id": "num", "prompt": "Convert", "expect": {"json_equals": {"value": 1e20}}},
                    {
                        "id": "id",
                        "kind": "control",
                        "prompt": "Return 1",
                        "expect": {"answer": "1"},
                    },
                ],
            }
        )
    )
    dest = tmp_path / filename
    plan = run("try", skill, "--suite", source, "--save-suite", dest)
    replay = run("try", skill, "--suite", dest)
    assert plan["skills"][0]["suite_sha256"] == replay["skills"][0]["suite_sha256"]


@pytest.mark.parametrize(
    "flags",
    [
        ["--run"],
        ["--run", "-m", "a", "--dry-run"],
        ["--run", "-m", "a", "--max-trials", "13"],
        ["--run", "-m", "a", "--save-suite", "x.json"],
        ["--run", "-m", "a", "--model", "a"],
    ],
)
def test_try_invalid_flags_never_launch(skill, flags):
    result = runner.invoke(cli.app, ["try", str(skill), *flags])
    assert result.exit_code == 2 and "No such" not in result.output
    if flags == ["--run"]:
        assert "--model" in result.stderr and "--from" not in result.stderr


def test_unscorable_candidate_can_use_reviewed_suite(skill, tmp_path, harness):
    suite = tmp_path / "suite.json"
    run("try", skill, "--save-suite", suite)
    manifest = skill / "SKILL.md"
    manifest.write_text("---\nname: custom\ndescription: Write creative stories.\n---\n")
    result = run("try", skill, "-m", "gain", "--run", code=1)
    assert result["skills"][0]["status"] == "needs_suite"
    assert not harness.calls
    reviewed = run("try", skill, "--suite", suite, "-m", "gain", "--run")
    assert reviewed["skills"][0]["source"] == "manual"
    manifest.write_text("---\nname: custom\ndescription: Requires an API key.\n---\n")
    assert (
        runner.invoke(
            cli.app, ["try", str(skill), "--suite", str(suite), "--run", "-m", "gain"]
        ).exit_code
        == 2
    )
    assert len(harness.calls) == 14


def human(*args):
    result = runner.invoke(cli.app, list(map(str, args)), env={"COLUMNS": "62", "NO_COLOR": "1"})
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def test_try_terminal_shows_next_step_and_decision_before_details(skill, harness):
    args = ["try", skill, "-m", "gain"]
    plan = human(*args)
    assert "--save-plan" not in plan and "--save-suite" in plan and "--run" in plan
    assert resolve_skill(str(skill), []).sha256 in plan
    trial = human(*args, "--run")
    replay = human("report", run("history")[0]["id"], "--details")
    for text in [trial, replay]:
        assert "INSTALL" in text and "KEEP" not in text
        assert "+10 tokens" in text and "6 verified" in text
        assert text.index("INSTALL") < text.index("6 verified")
        assert "Private instructions" not in text
    assert "SKIP" in human("try", skill, "-m", "tie", "--run")
    assert "REVIEW" in human("audit", skill, "-m", "unseen", "--run")


def test_upgrade_terminal_explains_change_and_replay(skill, harness, tmp_path):
    args = ["audit", skill, "--from", "gain", "--to", "harm"]
    planned = human(*args, "--save-plan", tmp_path / "plan.json")
    assert "--from" in planned and "--to" in planned and "--run" in planned
    trial = human(*args, "--run")
    replay = human("report", run("history")[0]["id"])
    for text in [trial, replay]:
        assert "gain → harm" in text and "-200.0 pp" in text
        assert "REMOVE" in text and "KEEP" in text and "Retest" in text
        assert "6 verified" in text and "+10 tokens" in text
    assert "All tasks" in replay and "including controls" in replay


def test_github_candidate_round_trip(skill, harness, monkeypatch):
    ref = "github:example/pack/skills/csv@v2"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("pack-v2/skills/csv/SKILL.md", (skill / "SKILL.md").read_bytes())
    monkeypatch.setattr(candidates, "_download", lambda path: archive.getvalue())
    args = ["try", ref, "-m", "gain"]
    plan = run(*args)["skills"][0]
    assert plan["path"] is None and plan["candidate_ref"] == ref
    display = human(*args)
    assert not harness.calls and ref in display and "GitHub" in display
    item = run(*args, "--sha256", plan["skill_sha256"], "--run")["skills"][0]
    assert item["decisions"]["gain"]["action"] == "install"
    report = run("report", item["run_id"])
    assert report["candidate_ref"] == ref and ref in human("report", item["run_id"])
    assert "skillabl8-candidate-" not in str(report)
    assert "Private instructions" not in str(report)


def test_try_run_requires_explicit_credentials(skill, monkeypatch):
    monkeypatch.delenv("CODEX_API_KEY")
    result = runner.invoke(cli.app, ["try", str(skill), "-m", "gain", "--run"])
    assert result.exit_code == 2 and "CODEX_API_KEY" in result.stderr


@pytest.fixture
def temperatures(skill):
    (skill / "SKILL.md").write_text(
        "---\nname: temperature\ndescription: Convert Celsius temperatures to Fahrenheit.\n---\n"
        + "".join(f"Input: {n}\nOutput: {n * 2 + 32}\n" for n in range(10, 70, 10))
    )
    return skill


@pytest.mark.parametrize("command", ["try", "audit"])
@pytest.mark.parametrize("model", ["temperature", "tie", "harm"])
def test_skill_cannot_certify_its_own_answer_key(temperatures, harness, command, model, tmp_path):
    args = [command, temperatures, "-m", model]
    draft = run(*args)["skills"][0]
    assert "replay" in draft["reason"].lower()
    item = run(*args, "--run")["skills"][0]
    decision = item["decisions"][model]
    assert decision["action"] == "review"
    assert "replay" in decision["reason"].lower()
    result = item["assessments"][model]
    assert result["recommendation"] == "insufficient_evidence"
    assert result["targets"]["complete_pairs"] == 6
    assert result["targets"]["p_value"] is None
    assert result["targets"]["delta"] == {"temperature": 1, "tie": 0, "harm": -1}[model]
    # A remote candidate disappears on exit. Replay must not depend on local files.
    (temperatures / "SKILL.md").unlink()
    html = tmp_path / "saved.html"
    report = run("report", item["run_id"], "--html", html)
    assert report["decisions"] == item["decisions"]
    assert report["summaries"][model]["verdict"] == "inconclusive"
    assert decision["reason"] in html.read_text()


@pytest.mark.parametrize(("count", "action"), [(0, "review"), (5, "review"), (6, "install")])
def test_edited_replay_counts_only_unseen_cases(temperatures, harness, tmp_path, count, action):
    path = tmp_path / "review.json"
    run("try", temperatures, "--save-suite", path)
    suite = json.loads(path.read_text())
    for i, task in enumerate(suite["tasks"]):
        task["id"] = f"edited-{i}"
    suite["tasks"][-1]["prompt"] = "An edited control prompt."
    suite["tasks"].reverse()
    suite["tasks"].extend(
        {
            "id": f"new-{n}",
            "prompt": f"Convert a fresh reading of {n} Celsius",
            "expect": {"answer": str(n * 9 / 5 + 32)},
        }
        for n in range(1, count + 1)
    )
    path.write_text(json.dumps(suite))
    args = ["try", temperatures, "--suite", path, "-m", "gain"]
    item = run(*args, "--run")["skills"][0]
    assert item["source"] == "manual"
    assert item["decisions"]["gain"]["action"] == action
    assert len(item["task_evidence"]["replayed"]) == 6
    assert item["assessments"]["gain"]["decision_targets"]["tasks"] == count
    assert "replay" in human("report", item["run_id"]).lower()


def test_legacy_eval_and_edited_audit_plan_cannot_certify_examples(temperatures, harness, tmp_path):
    path = tmp_path / "plan.json"
    run("audit", temperatures, "--save-plan", path)
    data = json.loads(path.read_text())
    suite = data["skills"][0]["suite"]
    suite["tasks"][-1]["id"] = "renamed-control"
    path.write_text(json.dumps(data))
    item = run("audit", "--plan", path, "-m", "gain", "--run")["skills"][0]
    assert item["decisions"]["gain"]["action"] == "review"
    suite_path = tmp_path / "suite.json"
    suite_path.write_text(json.dumps(suite))
    report = run("eval", temperatures, "--suite", suite_path, "-m", "gain")
    assert report["assessments"]["gain"]["recommendation"] == "insufficient_evidence"


@pytest.mark.parametrize("model", ["harm", "tie", "gain"])
def test_whitespace_duplicates_cannot_create_confidence(skill, harness, tmp_path, model):
    path = tmp_path / "plan.json"
    run("audit", skill, "--save-plan", path)
    data = json.loads(path.read_text())
    suite = data["skills"][0]["suite"]
    for i, task in enumerate(suite["tasks"][:-1]):
        task.update(prompt="Return" + " " * (i + 1) + "ok", expect={"answer": "ok"})
    path.write_text(json.dumps(data))
    s = tmp_path / "suite.json"
    s.write_text(json.dumps(suite))
    for args in (["audit", "--plan", path], ["try", skill, "--suite", s]):
        item = run(*args, "-m", model, "--run")["skills"][0]
        assert item["decisions"][model]["action"] == "review"
        assert "duplicate" in item["decisions"][model]["reason"].lower()
        assert item["assessments"][model]["targets"]["p_value"] is None
        assert run("report", item["run_id"])["summaries"][model]["p_value"] is None


def test_opposing_control_gains_require_review(skill, harness, tmp_path):
    path = tmp_path / "plan.json"
    run("audit", skill, "--save-plan", path)
    data = json.loads(path.read_text())
    suite = data["skills"][0]["suite"]
    suite["tasks"][-1:] = [
        {"id": f"c{i}", "kind": "control", "prompt": f"Control {i}", "expect": {"answer": "ok"}}
        for i in range(14)
    ]
    path.write_text(json.dumps(data))
    item = run("audit", "--plan", path, "-m", "opposite", "--run")["skills"][0]
    assert item["assessments"]["opposite"]["controls"]["verdict"] == "beneficial"
    assert item["decisions"]["opposite"]["action"] == "review"
    assert "control" in item["decisions"]["opposite"]["reason"].lower()
    assert run("report", item["run_id"])["summaries"]["opposite"]["delta"] == 0.35


@pytest.mark.parametrize("command", ["try", "audit"])
@pytest.mark.parametrize("first", [True, False])
def test_failed_peer_does_not_discard_a_complete_model(skill, harness, command, first):
    models = ["failed", "gain"] if first else ["gain", "failed"]
    result = run(command, skill, "-m", models[0], "-m", models[1], "--run", code=1)
    item = result["skills"][0]
    assert item["status"] == "incomplete" and item["decisions"]["failed"]["action"] == "review"
    assert item["decisions"]["gain"]["action"] == ("install" if command == "try" else "keep")
    assert run("report", item["run_id"], code=1)["decisions"] == item["decisions"]


def test_old_model_failure_keeps_new_result_but_blocks_upgrade(skill, harness):
    item = run("audit", skill, "--from", "failed", "--to", "gain", "--run", code=1)["skills"][0]
    assert item["decisions"]["gain"]["action"] == "keep"
    assert item["upgrade"]["action"] == "review" and item["upgrade"]["change"] is None
    assert "incomplete" in item["upgrade"]["reason"].lower()


def test_history_without_task_provenance_cannot_issue_an_action(skill, harness, tmp_path):
    item = run("audit", skill, "-m", "harm", "--run")["skills"][0]
    report = run("report", item["run_id"])
    assert report["decisions"]["harm"]["action"] == "remove"
    with sqlite3.connect(tmp_path / "records/runs.sqlite3") as db:
        manifest = json.loads(db.execute("SELECT manifest FROM runs").fetchone()[0])
        manifest.pop("task_evidence", None)
        data = json.dumps(manifest)
        digest = hashlib.sha256(data.encode() + Path(report["evidence"]).read_bytes()).hexdigest()
        db.execute("UPDATE runs SET manifest=?, digest=?", (data, digest))
    legacy = run("report", item["run_id"])
    assert legacy["status"] == "complete" and legacy["summaries"] == report["summaries"]
    assert legacy["decisions"]["harm"]["action"] == "review"
    assert legacy["assessments"]["harm"]["recommendation"] == "insufficient_evidence"


def test_implicit_policy_rejected_in_plan_before_launch(skill):
    (skill / "agents").mkdir()
    (skill / "agents/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n")
    for command in ("try", "audit"):
        item = run(command, skill)["skills"][0]
        assert item["status"] == "unsupported" and item["targets"] == 0
        assert "implicit" in item["reason"].lower()
        assert run(command, skill, "-m", "a", "--run", code=1)["planned_trials"] == 0


def test_saved_csv_template_cannot_override_declared_contract(skill, tmp_path, harness):
    old = tmp_path / "old.json"
    run("try", skill, "--save-suite", old)
    (skill / "SKILL.md").write_text(
        "---\nname: csv-helper\ndescription: Convert CSV to JSON using arrays of rows with numeric types.\n---\n"
    )
    assert run("try", skill)["skills"][0]["status"] == "needs_suite"
    for command in ("try", "eval"):
        args = [command, str(skill), "-m", "gain", "--suite", str(old)]
        if command == "try":
            args.append("--run")
        out = runner.invoke(cli.app, args)
        assert out.exit_code == 2 and "CSV" in out.stderr
        assert not harness.locations


def test_read_evidence_scope_is_explicit_in_all_reports(skill, harness, tmp_path):
    screen = human("try", skill, "-m", "gain", "--run")
    assert "process" in screen.lower() and "model received" in " ".join(screen.split())
    page = tmp_path / "report.html"
    replay = human("report", "--html", page)
    for text in [replay, page.read_text()]:
        assert "process" in text.lower() and "model received" in " ".join(text.split())
    assert "string fields" in " ".join(screen.split())


@pytest.mark.parametrize("size", [4096, 4097, 84104])
def test_large_skills_use_the_same_effect_and_evidence_checks(skill, harness, size):
    path = skill / "SKILL.md"
    path.write_bytes(path.read_bytes().ljust(size, b"x"))
    for command, gain, harm in [("audit", "keep", "remove"), ("try", "install", "skip")]:
        args = [command, skill, "-m", "gain", "-m", "harm", "-m", "unseen"]
        assert "4096 byte" not in human(*args)
        assert "read_limit" not in run(*args)["skills"][0]["task_evidence"]
        item = run(*args, "--run")["skills"][0]
        for model, effect, action in [
            ("gain", "beneficial", gain),
            ("harm", "harmful", harm),
            ("unseen", "beneficial", "review"),
        ]:
            d = item["decisions"][model]
            assert (d["effect"], d["action"]) == (effect, action)
            assert d["model_delivery"] == "unknown"
            assert d["not_observed_reads"] == (6 if model == "unseen" else 0)
            assert d["verified_reads"] + d["not_observed_reads"] == d["target_pairs"] == 6
            assert d["unknown_reads"] == 0
        assert run("report", item["run_id"])["decisions"] == item["decisions"]


def test_one_ambiguous_read_keeps_negative_effect_visible_but_blocks_removal(skill, harness):
    with (skill / "SKILL.md").open("a") as f:
        f.write("x" * 20000)
    original = harness.run

    async def ambiguous(base, task, model):
        reply = await original(base, task, model)
        if model == "harm" and task.id == "csv-rows" and reply.skill_read == "verified":
            return reply.model_copy(update={"skill_read": "unknown", "skill_read_evidence": None})
        return reply

    harness.run = ambiguous
    item = run("audit", skill, "--from", "gain", "--to", "harm", "--run")["skills"][0]
    d = item["decisions"]["harm"]
    assert d["action"] == item["upgrade"]["action"] == "review"
    assert d["effect"] == "harmful" and d["target_delta"] == -1
    assert (d["verified_reads"], d["unknown_reads"], d["not_observed_reads"]) == (5, 1, 0)
    screen = " ".join(human("report", item["run_id"]).split())
    assert "harmful" in screen and "5/6 verified" in screen and "1 unknown" in screen
    assert "Model delivery unknown" in screen and "REMOVE" not in screen


@pytest.mark.parametrize(
    ("previous", "action"),
    [({"read_limit": 4096}, "review"), ({"read_limit": None}, "remove"), ({}, "review")],
)
def test_legacy_read_checks_are_replayed_conservatively(skill, harness, tmp_path, previous, action):
    item = run("audit", skill, "-m", "harm", "--run")["skills"][0]
    report = run("report", item["run_id"])
    with sqlite3.connect(tmp_path / "records/runs.sqlite3") as db:
        manifest = json.loads(db.execute("SELECT manifest FROM runs").fetchone()[0])
        manifest["task_evidence"] = {"replayed": [], "duplicates": [], **previous}
        data = json.dumps(manifest)
        digest = hashlib.sha256(data.encode() + Path(report["evidence"]).read_bytes()).hexdigest()
        db.execute("UPDATE runs SET manifest=?, digest=?", (data, digest))
    legacy = run("report", item["run_id"])
    assert legacy["decisions"]["harm"]["action"] == action
    assert legacy["decisions"]["harm"]["target_delta"] == -1
    assert "read_limit" not in legacy["task_evidence"]


def test_example_replays_dont_inflate_the_decision_metric(temperatures, tmp_path, harness):
    path = tmp_path / "cases.json"
    run("try", temperatures, "--save-suite", path)
    suite = json.loads(path.read_text())
    suite["tasks"].extend(
        {"id": f"extra-{n}", "prompt": f"Test case {n}", "expect": {"answer": "new"}}
        for n in range(6)
    )
    path.write_text(json.dumps(suite))
    original = harness.run

    async def run_agent(base, task, model):
        return await original(base, task, "tie" if task.id.startswith("target-") else model)

    harness.run = run_agent
    data = run("try", temperatures, "-m", "gain", "--suite", path, "--run")["skills"][0]
    assert data["assessments"]["gain"]["targets"]["delta"] == 0.5
    assert data["assessments"]["gain"]["decision_targets"]["delta"] == 1.0
    assert data["decisions"]["gain"]["action"] == "install"
    assert data["decisions"]["gain"]["effect"] == "beneficial"
    assert data["decisions"]["gain"]["verified_reads"] == 6
    assert data["decisions"]["gain"]["unknown_reads"] == 0
    assert data["decisions"]["gain"]["not_observed_reads"] == 0
    page = tmp_path / "mixed.html"
    terminal = human("report", data["run_id"], "--html", page)
    assert "New cases" in terminal and "+100.0 pp" in terminal
    assert "New cases" in page.read_text()
    assert "6 example replays" in " ".join(terminal.split())


@pytest.mark.parametrize("ending", [".", "。", "!", "？", " ."])
def test_tiny_punctuation_changes_cannot_turn_examples_into_independent_evidence(
    temperatures, harness, tmp_path, ending
):
    path = tmp_path / "cases.json"
    run("try", temperatures, "--save-suite", path)
    suite = json.loads(path.read_text())
    for task in suite["tasks"][:-1]:
        task["prompt"] += ending
    path.write_text(json.dumps(suite))
    item = run("try", temperatures, "-m", "gain", "--suite", path, "--run")["skills"][0]
    assert item["decisions"]["gain"]["action"] == "review"
    assert len(item["task_evidence"]["replayed"]) == 6


def test_upgrade_change_uses_the_same_new_targets_as_decisions(temperatures, tmp_path, harness):
    path = tmp_path / "plan.json"
    run("audit", temperatures, "--save-plan", path)
    plan = json.loads(path.read_text())
    plan["skills"][0]["suite"]["tasks"].extend(
        {"id": f"extra-{n}", "prompt": f"Test case {n}", "expect": {"answer": "new"}}
        for n in range(6)
    )
    path.write_text(json.dumps(plan))
    original = harness.run

    async def run_agent(base, task, model):
        return await original(
            base, task, "tie" if model == "new" and task.id.startswith("target-") else model
        )

    harness.run = run_agent
    result = run("audit", "--plan", path, "--from", "old", "--to", "new", "--run")["skills"][0]
    assert result["upgrade"]["action"] == "keep"
    assert result["assessments"]["new"]["targets"]["delta"] == 0.5
    assert result["upgrade"]["change"] == 0
    for d in result["decisions"].values():
        assert d["verified_reads"] == d["target_pairs"] == 6 and d["target_delta"] == 1.0
    assert run("report", result["run_id"])["upgrade"] == result["upgrade"]


def test_eval_custom_large_package_can_still_score_without_read_claims(skill, harness, tmp_path):
    path = tmp_path / "suite.json"
    run("try", skill, "--save-suite", path)
    with (skill / "SKILL.md").open("a") as f:
        f.write("x" * (257 * 1024))
    result = run("eval", skill, "-m", "gain", "--suite", path)
    assert result["recorded"] == 14
    assert result["assessments"]["gain"]["recommendation"] == "insufficient_evidence"
    assert result["assessments"]["gain"]["targets"]["verdict"] == "inconclusive"
    assert "independent" in result["assessments"]["gain"]["reason"]


def test_harmful_candidate_is_not_told_to_remove_an_uninstalled_skill(skill, harness):
    item = run("try", skill, "-m", "harm", "--run")["skills"][0]
    assert item["decisions"]["harm"]["action"] == "skip"
    assert "removal" not in item["decisions"]["harm"]["reason"].lower()
