"""Exercise the public command without any model credentials or external calls."""

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli
from skillabl8.agent import Arm, Completion, SkillRead
from skillabl8.skills import Skill
from skillabl8.store import Store
from skillabl8.suite import Task

runner = CliRunner()


def package(root: Path, folder: str, description: str, body: str = "private-body") -> Path:
    path = root / folder
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(
        f"---\nname: same-name\ndescription: {description}\n---\n{body}\n"
    )
    return path.resolve()


def invoke(*args: str | Path, code: int = 0) -> dict:
    result = runner.invoke(cli.app, ["audit", *map(str, args), "--json"])
    assert result.exit_code == code, (result.output, result.exception)
    assert not result.stderr
    return json.loads(result.stdout)


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "history"))
    monkeypatch.delenv("CODEX_API_KEY", raising=False)
    monkeypatch.setattr(cli, "default_roots", lambda: [tmp_path / "skills"])
    monkeypatch.setattr(cli, "Codex", lambda: pytest.fail("unexpected Codex launch"))


@pytest.fixture
def csv_skill(tmp_path: Path) -> Path:
    return package(tmp_path / "skills", "csv", "Convert CSV to JSON.")


class AgentDouble:
    name = "codex"
    version = "test"

    def __init__(self):
        self.workspaces: dict[Path, tuple[Skill, Arm]] = {}
        self.calls: list[tuple[Path, str, str, Arm]] = []
        self.reject_check: int | None = None
        self.error = False
        self.read: SkillRead = "verified"

    async def check(self, base: Path, skill: Skill, arm: Arm):
        assert base not in self.workspaces
        self.workspaces[base] = skill, arm
        files = list((base / "work").rglob("SKILL.md"))
        if arm == "enabled":
            assert len(files) == 1
            assert files[0].read_bytes() == (skill.path / "SKILL.md").read_bytes()
        else:
            assert files == []
        if len(self.workspaces) == self.reject_check:
            raise ValueError("Unexpected skill visible")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        skill, arm = self.workspaces[base]
        self.calls.append((skill.path, model, task.id, arm))
        await asyncio.sleep(0)
        if self.error:
            raise TimeoutError("private-error-detail")
        enabled = arm == "enabled"
        correct = enabled if model != "regressed" else not enabled
        if task.kind == "control":
            correct = not enabled or model not in {"interference", "uncertain-control"}
        if model == "tie":
            correct = True
        answer = task.expect.answer or json.dumps(task.expect.json_equals)
        read = self.read if enabled else "unknown"
        if enabled and model == "uncertain-control" and task.kind == "control":
            read = "unknown"
        if enabled and model == "control-only" and task.kind == "target":
            read = "not_observed"
        if enabled and model == "one-unknown" and task.id == "csv-rows":
            read = "unknown"
        return Completion(
            answer=answer if correct else "wrong",
            skill_read=read,
            skill_read_evidence="codex_cat" if read == "verified" else None,
        )


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> AgentDouble:
    agent = AgentDouble()
    monkeypatch.setattr(cli, "Codex", lambda: agent)
    return agent


def test_default_local_only_plan_private_reusable_and_no_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, csv_skill: Path
):
    monkeypatch.setenv("CODEX_API_KEY", "not-used")
    root = tmp_path / "skills"
    package(root, "copy", "Classify private examples.", "Input: private-in\nOutput: private-out")
    package(root, "editor", "Write creative stories.")
    package(root, "remote", "Use an MCP server.")
    (root / "alias").symlink_to(csv_skill, target_is_directory=True)
    local = invoke()
    assert local["trials_per_model"] == 18 and local["planned_trials"] is None
    assert {item["status"] for item in local["skills"]} == {"ready", "needs_suite", "unsupported"}
    assert len(local["skills"]) == 4 and "private" not in json.dumps(local["skills"]).replace(
        str(root), ""
    )
    assert not (tmp_path / "history").exists()
    saved = tmp_path / "plan.json"
    planned = invoke(root, "-m", "old", "-m", "new", "--runs", "2", "--save-plan", saved)
    assert planned["planned_trials"] == 72
    assert saved.stat().st_mode & 0o077 == 0
    original = saved.read_bytes()
    assert b"private-out" in original and b"private-body" not in original
    assert invoke("--plan", saved)["skills"] == planned["skills"]
    assert runner.invoke(cli.app, ["audit", "--save-plan", str(saved)]).exit_code == 2
    assert saved.read_bytes() == original
    assert not (tmp_path / "history").exists()


def test_plan_cannot_be_saved_inside_a_skill(csv_skill: Path, tmp_path: Path):
    alias = tmp_path / "redirect"
    alias.symlink_to(csv_skill, target_is_directory=True)
    dest = str(alias / "plan.json")
    result = runner.invoke(cli.app, ["audit", "--save-plan", dest])
    assert result.exit_code == 2 and "outside" in result.stderr
    assert not Path(dest).exists()


def test_edit_plan_and_revalidate_identity_and_controls(tmp_path: Path, csv_skill: Path):
    saved = tmp_path / "plan.json"
    original = invoke("--save-plan", saved)["skills"][0]
    document = json.loads(saved.read_text())
    tasks = document["skills"][0]["suite"]["tasks"]
    tasks[0]["prompt"] = "New CSV case"
    saved.write_text(json.dumps(document))
    edited = invoke("--plan", saved)["skills"][0]
    assert edited["source"] == "manual" and edited["suite_sha256"] != original["suite_sha256"]
    tasks.pop()
    saved.write_text(json.dumps(document))
    args = ["audit", "--plan", str(saved), "--run", "-m", "candidate"]
    assert "target and control" in runner.invoke(cli.app, args).stderr
    (csv_skill / "reference.txt").write_text("changed")
    assert "changed" in runner.invoke(cli.app, args).stderr


@pytest.mark.parametrize(
    "bad",
    [
        '{"version":1,"version":1,"skills":[]}',
        '{"version":true,"skills":[]}',
        '{"skills":[]}',
        '{"version":1,"skills":[{"private-in":"private-out"}]}',
    ],
)
def test_plan_rejects_ambiguous_input_without_echo(tmp_path: Path, bad: str):
    saved = tmp_path / "plan.json"
    saved.write_text(bad)
    result = runner.invoke(cli.app, ["audit", "--plan", str(saved), "--json"])
    assert result.exit_code == 2 and not result.stdout and "private-" not in result.stderr


@pytest.mark.parametrize(
    ("extra", "fragment"),
    [
        ([], "--model"),
        (["-m", "a", "--dry-run"], "--dry-run"),
        (["-m", "a", "-m", "a"], "Duplicate"),
        (["-m", "a", "--runs", "8"], "112"),
        (["-m", "a", "--max-trials", "13"], "14"),
        (["-m", "a"], "CODEX_API_KEY"),
    ],
)
def test_no_unapproved_calls(csv_skill: Path, extra: list[str], fragment: str):
    result = runner.invoke(cli.app, ["audit", str(csv_skill), "--run", *extra])
    assert result.exit_code == 2 and fragment in result.stderr
    assert runner.invoke(cli.app, ["audit", "--run", "-m", "a"]).exit_code == 2


def test_no_scorable_skill_never_runs(tmp_path: Path):
    root = package(tmp_path, "open", "Write a poem.")
    out = invoke(root, "-m", "a", "--run", code=1)
    assert out["skills"][0]["status"] == "needs_suite" and not out["planned_trials"]


def test_two_packages_two_models_distinct_pairs_and_reopened_results(
    csv_skill: Path, tmp_path: Path, stub: AgentDouble, monkeypatch: pytest.MonkeyPatch
):
    second = package(tmp_path / "skills", "other", "Convert CSV to JSON.", "Other instructions")
    saved = tmp_path / "draft.json"
    invoke("--save-plan", saved)
    args = ["--plan", saved, "-m", "improved", "-m", "regressed", "--jobs", "3"]
    check = invoke(*args, "--dry-run")
    assert len(stub.workspaces) == 4 and not stub.calls
    assert not (tmp_path / "history").exists()
    assert all(c["status"] == "preflight_passed" for c in check["skills"])
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    result = invoke(*args, "--run")
    assert len(stub.calls) == len(set(stub.calls)) == result["planned_trials"] == 56
    assert {path for path, *_ in stub.calls} == {csv_skill, second}
    assert len(stub.workspaces) == 64 and not any(p.exists() for p in stub.workspaces)
    assert len({item["run_id"] for item in result["skills"]}) == 2
    for skill in result["skills"]:
        for model, decision in [("improved", "keep"), ("regressed", "disable")]:
            data = skill["assessments"][model]
            assert data["recommendation"] == decision
            assert data["target_reads"]["verified"] == 6
            assert data["targets"]["p_value"] == 0.03125
        report = runner.invoke(cli.app, ["report", skill["run_id"], "--json"])
        assert json.loads(report.stdout)["assessments"] == skill["assessments"]
        details = runner.invoke(cli.app, ["report", skill["run_id"], "--details"])
        assert all(s in details.stdout for s in ["KEEP", "DISABLE", "json_equals", "verified"])
    assert invoke()["skills"] == invoke("--plan", saved)["skills"]


@pytest.mark.parametrize(
    ("model", "read", "decision", "reason"),
    [
        ("interference", "verified", "optimize", "regressions"),
        ("tie", "verified", "insufficient_evidence", "no clear target effect"),
        ("improved", "not_observed", "insufficient_evidence", "No read observed"),
        ("improved", "unknown", "insufficient_evidence", "unknown"),
        ("control-only", "verified", "insufficient_evidence", "No read observed"),
        ("one-unknown", "verified", "insufficient_evidence", "lack verified reads"),
        ("uncertain-control", "verified", "insufficient_evidence", "lack verified reads"),
    ],
)
def test_no_false_attribution(
    csv_skill: Path,
    stub: AgentDouble,
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    read: SkillRead,
    decision: str,
    reason: str,
):
    stub.read = read
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    out = invoke(csv_skill, "-m", model, "--run")
    result = out["skills"][0]["assessments"][model]
    assert result["recommendation"] == decision
    assert reason in result["reason"]
    if model == "control-only":
        assert result["target_reads"]["not_observed"] == 6
        assert result["control_reads"]["verified"] == 1
    if model == "uncertain-control":
        assert (
            result["unverified_changes"] == result["control_regressions"] == ["control-reference"]
        )


def test_whole_batch_preflight_and_stop_on_error(
    csv_skill: Path,
    tmp_path: Path,
    stub: AgentDouble,
    monkeypatch: pytest.MonkeyPatch,
):
    root = tmp_path / "skills"
    package(root, "second", "Convert CSV to JSON.")
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    stub.reject_check = 4
    result = runner.invoke(cli.app, ["audit", str(root), "--run", "-m", "a"])
    assert result.exit_code == 2 and not stub.calls and not (tmp_path / "history").exists()
    stub.reject_check = None
    stub.error = True
    report = invoke(root, "--run", "-m", "a", code=1)
    assert len(stub.calls) == 1
    assert [s["status"] for s in report["skills"]] == ["incomplete", "not_run"]
    assert report["skills"][0]["assessments"]["a"]["recommendation"] == "insufficient_evidence"
    assert len(Store(tmp_path / "history").history(3)) == 1
    assert "private-error-detail" not in json.dumps(report)


def test_history_from_before_trace_and_task_roles_remains_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stub: AgentDouble
):
    # Model an old, finalized report. Neither the checksum nor the historical
    # task fingerprint may change when a new release opens it.
    run = json.loads(runner.invoke(cli.app, ["demo", "--json"]).stdout)
    store = Store(tmp_path / "history")
    path = Path(run["evidence"])
    trials = [json.loads(line) for line in path.read_bytes().splitlines()]
    for t in trials:
        del t["skill_read"], t["skill_read_evidence"]
    data = b"".join((json.dumps(t) + "\n").encode() for t in trials)
    path.write_bytes(data)
    with sqlite3.connect(store.db) as db:
        plan = json.loads(db.execute("select manifest from runs").fetchone()[0])
        del plan["suite_source"], plan["purpose"], plan["candidate_ref"]
        for task in plan["suite"]["tasks"]:
            del task["kind"]
        manifest = json.dumps(plan)
        digest = hashlib.sha256(manifest.encode() + data).hexdigest()
        db.execute("update runs set manifest=?, digest=?", (manifest, digest))
    old = store.report()
    assert old.purpose == "eval" and old.candidate_ref is None
    assert not old.decisions and old.upgrade is None
    assert old.suite_sha256 == run["suite_sha256"]
    assert old.assessments["fixture"].reads.unknown == 3
    assert old.summaries["fixture"].model_dump() == run["summaries"]["fixture"]


def test_unfinished_or_inconsistent_read_evidence_has_no_recommendation(
    csv_skill: Path,
    tmp_path: Path,
    stub: AgentDouble,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    invoke(csv_skill, "--run", "-m", "ok")
    store = Store(tmp_path / "history")
    with sqlite3.connect(store.db) as db:
        db.execute("update runs set digest=NULL")
    report = store.report()
    assert report.assessments["ok"].recommendation == "insufficient_evidence"
    assert report.assessments["ok"].targets.verdict == "inconclusive"
    records = report.evidence
    records.write_bytes(records.read_bytes().replace(b'"codex_cat"', b"null", 1))
    with pytest.raises(ValueError, match="read evidence"):
        store.report()


def test_repeated_easy_example_cannot_establish_usefulness(
    tmp_path: Path, stub: AgentDouble, monkeypatch: pytest.MonkeyPatch
):
    path = package(tmp_path, "tiny", "Map each label.", "Input: green\nOutput: GRN")
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    data = invoke(path, "--run", "-m", "ok", "--runs", "7")
    result = data["skills"][0]["assessments"]["ok"]
    assert result["target_reads"]["verified"] == 7
    assert result["targets"]["task_wins"] == 1 and result["targets"]["wins"] == 7
    assert result["recommendation"] == "insufficient_evidence"


def test_local_packs_selected_from_intent_and_skips_are_explicit(tmp_path: Path):
    root = tmp_path / "skills"
    package(root, "a", "Use when implementing features.", "# Test-Driven Development")
    package(root, "b", "Perform code reviews.")
    package(root, "c", "Surgical code refactoring to improve maintainability.")
    for i in range(6):
        package(root, f"d{i}", "Creative writing for an audience.")
    package(root, "e", "Perform code reviews.", "Requires an API key.")
    batch = invoke("-m", "old", "-m", "new")
    assert [i["source"] for i in batch["skills"] if i["targets"]] == [
        "test_design",
        "review",
        "refactor",
    ]
    assert batch["planned_trials"] == 84
    assert batch["skills"][-1]["status"] == "unsupported"
    short = runner.invoke(cli.app, ["audit"])
    assert "--details" in short.stdout and "6 needs suite" in short.stdout
    full = runner.invoke(cli.app, ["audit", "--details"])
    assert str((root / "d5").resolve()) in full.stdout and "private-body" not in full.output


def test_supply_a_missing_suite_and_block_substring_only_advice(
    tmp_path: Path,
    stub: AgentDouble,
    monkeypatch: pytest.MonkeyPatch,
):
    root = tmp_path / "skills"
    package(root, "custom", "Rewrite these release notes.")
    plan = tmp_path / "custom.json"
    assert invoke("--save-plan", plan)["skills"][0]["status"] == "needs_suite"
    data = json.loads(plan.read_bytes())
    tasks = [
        {"id": f"test-{i}", "prompt": f"Describe release {i}", "expect": {"contains": ["null"]}}
        for i in range(6)
    ]
    tasks.append(
        {"id": "other", "kind": "control", "prompt": "Return 1", "expect": {"answer": "1"}}
    )
    data["skills"][0]["suite"] = {"version": 1, "tasks": tasks}
    plan.write_text(json.dumps(data))
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    result = invoke("--plan", plan, "-m", "m", "--run")["skills"][0]
    assert result["source"] == "manual"
    assessment = result["assessments"]["m"]
    assert assessment["targets"]["verdict"] == "beneficial"
    assert assessment["recommendation"] == "insufficient_evidence"
    assert "Substring" in assessment["reason"]


def test_human_batch_explains_read_outcome_and_links_run(
    csv_skill: Path,
    stub: AgentDouble,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("CODEX_API_KEY", "stub")
    out = runner.invoke(
        cli.app,
        ["audit", str(csv_skill), "-m", "interference", "--run"],
        env={"COLUMNS": "62", "NO_COLOR": "1"},
    )
    assert out.exit_code == 0
    assert all(
        token in out.stdout
        for token in (
            "OPTIMIZE",
            "6 verified",
            "control-reference",
            "p=0.03125",
            "beneficial",
            Store(tmp_path / "history").history(1)[0].id,
        )
    )
    assert "private-body" not in out.output and "\x1b" not in out.output
