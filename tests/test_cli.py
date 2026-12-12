import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli
from skillabl8.agent import Arm, Completion
from skillabl8.demo import EXAMPLE
from skillabl8.skills import Skill
from skillabl8.suite import Task

runner = CliRunner()
EVAL = [
    "eval",
    str(EXAMPLE / "ticket-code"),
    "--suite",
    str(EXAMPLE / "suite.yaml"),
    "-m",
    "older",
    "-m",
    "newer",
    "--json",
]


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CODEX_API_KEY", raising=False)


def test_scan_and_version():
    assert runner.invoke(cli.app, ["--version"]).stdout.startswith("skillabl8 ")
    result = runner.invoke(cli.app, ["scan", str(EXAMPLE), "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert not data["warnings"]
    assert [s["name"] for s in data["skills"]] == ["ticket-code"]


def test_offline_demo_reopens_and_reports_tampering(tmp_path: Path):
    result = runner.invoke(cli.app, ["demo", "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["agent"] == "demo" and report["recorded"] == 6
    records = Path(report["evidence"])
    assert records.is_relative_to(tmp_path.resolve())
    rows = [json.loads(line) for line in records.read_text().splitlines()]
    assert len(rows) == 6 and all(t["loaded"] is None for t in rows)
    assert all(t["visible"] == (t["arm"] == "enabled") for t in rows)
    summary = report["summaries"]["fixture"]
    assert (summary["wins"], summary["ties"], summary["verdict"]) == (2, 1, "inconclusive")
    assert "Synthetic" in runner.invoke(cli.app, ["report"]).stdout
    assert "double-charge" in runner.invoke(cli.app, ["report", "--details"]).stdout
    assert summary["per_task"]["login"]["baseline_passes"] == 0
    assert summary["per_task"]["login"]["enabled_passes"] == 1
    assert json.loads(runner.invoke(cli.app, ["report", report["id"], "--json"]).stdout) == report
    records.write_bytes(records.read_bytes().replace(b'"answer":"42"', b'"answer":"0"'))
    broken = runner.invoke(cli.app, ["report", "--json"])
    assert broken.exit_code == 2 and not broken.stdout
    assert "evidence" in broken.stderr.lower()


class Stub:
    name = "codex"
    version = "test"

    def __init__(self):
        self.checks: list[Arm] = []
        self.workspaces: set[Path] = set()
        self.executor_error = False

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        assert (base / "work/.agents/skills/target/SKILL.md").is_file() == (arm == "enabled")
        assert base not in self.workspaces
        self.checks.append(arm)
        self.workspaces.add(base)

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        await asyncio.sleep(0)
        if self.executor_error and task.id == "login" and model == "older":
            raise TimeoutError
        return Completion(answer="42", input_tokens=9, output_tokens=1)


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Stub:
    fake = Stub()
    monkeypatch.setattr(cli, "Codex", lambda: fake)
    return fake


def test_no_key_dry_run_verifies_both_arms_without_writes(
    stub: Stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-used")
    result = runner.invoke(cli.app, [*EVAL, "--runs", "3", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["planned_trials"] == 36
    assert stub.checks == ["baseline", "enabled"]
    assert not any(path.exists() for path in stub.workspaces)
    assert not (tmp_path / "data").exists()
    live = runner.invoke(cli.app, EVAL)
    assert live.exit_code == 2 and "CODEX_API_KEY" in live.stderr
    assert not (tmp_path / "data").exists()


def test_duplicate_model_and_directory_overlap_rejected(stub: Stub, tmp_path: Path):
    for args in (["-m", "older"], ["--data-dir", str(EXAMPLE / "ticket-code/data")]):
        result = runner.invoke(cli.app, [*EVAL, "--dry-run", *args])
        assert result.exit_code == 2 and not stub.checks
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("error", [True, False])
def test_paired_cli_distinguishes_agent_errors_and_failed_tasks(
    error: bool, stub: Stub, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CODEX_API_KEY", "ignored-by-stub")
    stub.executor_error = error
    result = runner.invoke(cli.app, [*EVAL, "--runs", "2", "--jobs", "1" if error else "3"])
    assert result.exit_code == int(error), result.output
    report = json.loads(result.stdout)
    assert len(stub.checks) == report["recorded"] + 2
    assert not any(p.exists() for p in stub.workspaces)
    assert report["expected"] == 24
    # After one timeout stop the affected model. Other models still run.
    assert report["recorded"] == (17 if error else 24)
    assert report["summaries"]["older"]["incomplete_pairs"] == (4 if error else 0)
    assert report["summaries"]["newer"]["baseline_rate"] == pytest.approx(1 / 3)
    assert report["summaries"]["newer"]["complete_pairs"] == 6
    assert len(report["errors"]) == (2 if error else 0)
    assert runner.invoke(cli.app, ["report"]).exit_code == int(error)


def test_isolation_failure_stops_all_models(stub: Stub, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CODEX_API_KEY", "ignored-by-stub")
    check = stub.check

    async def contaminated(base: Path, skill: Skill, arm: Arm):
        await check(base, skill, arm)
        if len(stub.checks) > 2:
            raise ValueError("workspace changed")

    monkeypatch.setattr(stub, "check", contaminated)
    result = runner.invoke(cli.app, EVAL)
    assert result.exit_code == 1
    report = json.loads(result.stdout)
    assert report["recorded"] == 1 and len(stub.checks) == 3
    assert "workspace changed" in report["errors"][0]
    assert all(s["complete_pairs"] == 0 for s in report["summaries"].values())


def test_history_keeps_old_runs_addressable():
    def query(*args):
        result = runner.invoke(cli.app, [*args, "--json"])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    assert query("history") == []
    first, second = query("demo"), query("demo")
    assert [run["id"] for run in query("history")] == [second["id"], first["id"]]
    assert len(query("history", "-n", "1")) == 1
    assert query("report") == second
    assert query("report", first["id"]) == first


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ([], ["SkillAbl8", "demo", "scan", "eval", "report", "history", "--version"]),
        (["eval"], ["--suite", "--model", "--dry-run", "--jobs", "SKILLABL8_HOME", "charges"]),
        (["report"], ["[RUN_ID]", "--details", "--json"]),
        (["scan"], ["[DIR]...", "--json"]),
    ],
)
def test_help_includes_correct_arguments_and_options(command: list[str], expected: list[str]):
    result = runner.invoke(cli.app, [*command, "-h"])
    assert result.exit_code == 0
    assert all(word in result.stdout for word in expected)
    assert "[[" not in result.stdout


def test_human_eval_preflight_progress_and_results(stub: Stub, monkeypatch: pytest.MonkeyPatch):
    args = EVAL[:-1]
    dry = runner.invoke(cli.app, [*args, "--dry-run"])
    assert dry.exit_code == 0 and "12 trials" in dry.stdout and "No model" in dry.stdout
    monkeypatch.setenv("CODEX_API_KEY", "ignored-by-stub")
    run = runner.invoke(cli.app, args, env={"COLUMNS": "80"})
    assert run.exit_code == 0, run.output
    assert "12/12" in run.stderr and "PASS" in run.stderr and "FAIL" in run.stderr
    assert "PASS" not in run.stdout and "FAIL" not in run.stdout
    assert run.stdout.count("INCONCLUSIVE") == 2
    assert "Tokens in" in run.stdout and "Tokens out" in run.stdout
    assert "older" in run.stdout and "newer" in run.stdout


def test_live_progress_keeps_counter_at_narrow_width(stub: Stub, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CODEX_API_KEY", "ignored-by-stub")
    result = runner.invoke(
        cli.app,
        EVAL[:-1],
        env={
            "COLUMNS": "44",
            "TERM": "xterm-256color",
            "TTY_COMPATIBLE": "1",
            "TTY_INTERACTIVE": "1",
            "NO_COLOR": "1",
        },
    )
    assert result.exit_code == 0, result.output
    assert "12/12" in result.stderr and "PASS" in result.stderr and "FAIL" in result.stderr
    assert "\r" not in result.stdout
