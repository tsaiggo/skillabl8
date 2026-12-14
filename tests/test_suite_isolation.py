"""Private rubrics and Codex instructions must stay outside new workspaces."""

import io
import json
import zipfile
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from skillabl8 import candidates, cli
from skillabl8.skills import resolve_skill
from skillabl8.suite import Suite, load_suite

runner = CliRunner()


@pytest.fixture
def skill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    package = tmp_path / "example"
    package.mkdir()
    (package / "SKILL.md").write_text("---\nname: lookup\ndescription: Look up a test code.\n---\n")
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "history"))
    monkeypatch.setenv("CODEX_API_KEY", "test-only")
    monkeypatch.setattr(cli, "Codex", lambda: pytest.fail("launched Codex before validation"))
    return package


@pytest.fixture
def suite(tmp_path: Path) -> Path:
    path = tmp_path / "suite.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "tasks": [
                    {
                        "id": "lookup",
                        "prompt": "Find value",
                        "expect": {"answer": "PRIVATE-ANSWER"},
                    },
                    {
                        "id": "control",
                        "kind": "control",
                        "prompt": "Say ok",
                        "expect": {"answer": "ok"},
                    },
                ],
            }
        )
    )
    return path


def rejected(*args: str | Path) -> str:
    result = runner.invoke(cli.app, [*(str(arg) for arg in args), "--json"])
    assert result.exit_code == 2, (result.output, result.exception)
    assert not result.stdout and "PRIVATE" not in result.stderr
    return result.stderr


@pytest.mark.parametrize("command", ["try", "eval"])
@pytest.mark.parametrize("layout", ["nested", "symlink", "copied", "normalized"])
def test_suite_cannot_travel_with_the_skill(skill: Path, suite: Path, command: str, layout: str):
    folder = skill / "evals"
    folder.mkdir()
    nested = folder / "test.json"
    if layout == "nested":
        suite = suite.rename(nested)
    elif layout == "symlink":
        suite.rename(nested)
        suite.symlink_to(nested)
    elif layout == "copied":
        (skill / "arbitrary.bin").write_bytes(suite.read_bytes())
    else:
        (folder / "case.yaml").write_text(yaml.safe_dump(json.loads(suite.read_bytes())))
    original = resolve_skill(str(skill), [])
    err = rejected(command, skill, "-m", "model", "--suite", suite, "--dry-run")
    assert "outside" in err and "skill" in err.lower()
    assert resolve_skill(str(skill), []) == original
    assert not (skill.parent / "history").exists()


def test_remote_candidate_also_excludes_a_bundled_answer_key(
    skill: Path, suite: Path, monkeypatch: pytest.MonkeyPatch
):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("pkg/SKILL.md", (skill / "SKILL.md").read_bytes())
        archive.writestr("pkg/refs/exercises", suite.read_bytes())
    monkeypatch.setattr(candidates, "_download", lambda path: buf.getvalue())
    assert "outside" in rejected("try", "github:example/package", "--suite", suite)


def test_unrelated_package_files_are_not_answer_keys(skill: Path, suite: Path):
    folder = skill / "evals"
    folder.mkdir()
    (folder / "unrelated.yaml").write_text("other: not a suite\n")
    (folder / "broken.json").write_text("invalid PRIVATE config")
    (skill / "asset.bin").write_bytes(b"X" * suite.stat().st_size)
    result = runner.invoke(cli.app, ["try", str(skill), "--suite", str(suite), "--json"])
    assert result.exit_code == 0 and "PRIVATE" not in result.output
    assert json.loads(result.stdout)["skills"][0]["status"] == "ready"


def write_plan(skill: Path, suite: Path) -> Path:
    plan = skill.parent / "plan.json"
    selected = resolve_skill(str(skill), [])
    plan.write_text(
        json.dumps(
            {
                "version": 1,
                "skills": [
                    {
                        "name": selected.name,
                        "path": str(selected.path),
                        "skill_sha256": selected.sha256,
                        "suite": json.loads(suite.read_bytes()),
                    }
                ],
            }
        )
    )
    return plan


def test_audit_plan_cannot_embed_a_suite_staged_in_the_skill(skill: Path, suite: Path):
    (skill / "evals").mkdir()
    (skill / "evals/key.yaml").write_text(yaml.safe_dump(json.loads(suite.read_bytes())))
    assert "outside" in rejected("audit", "--plan", write_plan(skill, suite), "--dry-run")


def test_relabeling_tasks_cannot_hide_a_partial_answer_key(skill: Path, suite: Path):
    raw = json.loads(suite.read_bytes())
    entry = raw["tasks"][0]
    entry["id"] = "renamed"
    (skill / "evals.json").write_text(json.dumps({"version": 1, "tasks": [entry]}))
    assert "outside" in rejected("try", skill, "--suite", suite)
    # Sharing a generic control alone is not target leakage.
    (skill / "evals.json").write_text(json.dumps({"version": 1, "tasks": [raw["tasks"][1]]}))
    assert runner.invoke(cli.app, ["try", str(skill), "--suite", str(suite)]).exit_code == 0


@pytest.mark.parametrize("large", [True, False])
def test_bounded_inspection_cannot_silently_skip_unchecked_rubrics(
    skill: Path, suite: Path, large: bool
):
    folder = skill / "evals"
    folder.mkdir()
    if large:
        (folder / "large.json").write_bytes(b" " * (4 * 1024 * 1024 + 1))
    else:
        for i in range(129):
            (folder / f"case-{i}.json").write_text("{}")
    assert "outside" in rejected("try", skill, "--suite", suite)


@pytest.mark.parametrize("output", [False, True])
@pytest.mark.parametrize("filename", ["AGENTS.override.md", "src/AgEnTs.OVERRIDE.md"])
def test_reject_agent_instructions_before_launch_but_reopen_old_tasks(
    skill: Path, suite: Path, output: bool, filename: str
):
    data = json.loads(suite.read_bytes())
    task = data["tasks"][0]
    target = task["expect"] if output else task
    target["files"] = {filename: "PRIVATE-INSTRUCTION"}
    suite.write_text(json.dumps(data))
    assert "AGENTS.override.md" in rejected("try", skill, "--suite", suite)
    assert "AGENTS.override.md" in rejected("eval", skill, "-m", "model", "--suite", suite)
    assert "AGENTS.override.md" in rejected(
        "audit", "--plan", write_plan(skill, suite), "--dry-run"
    )
    legacy = Suite.model_validate_json(suite.read_bytes())
    assert Suite.model_validate_json(legacy.model_dump_json()).sha256 == legacy.sha256
    with pytest.raises(ValueError, match="AGENTS.override.md"):
        legacy.tasks[0].prepare(skill.parent)
    assert not (skill.parent / filename).exists()


@pytest.mark.parametrize("command", ["try", "eval"])
def test_syntax_and_validation_errors_do_not_echo_private_task_data(
    command: str, skill: Path, suite: Path
):
    bad = suite.with_suffix(".yaml")
    bad.write_text('version: 1\ntasks:\n  - id: t\n    prompt: "PRIVATE-PROMPT" : extra\n')
    err = rejected(command, skill, "-m", "m", "--suite", bad)
    assert "YAML" in err and "line 4" in err and "column" in err
    bad.write_text("version: 1\ntasks: []\nPRIVATE-EXTRA: unrelated\n")
    assert "suite" in rejected(command, skill, "-m", "m", "--suite", bad).lower()
    suite.write_text('{"PRIVATE-JSON":}')
    assert "JSON" in rejected(command, skill, "-m", "m", "--suite", suite)


def test_no_private_invalid_task_path_in_diagnostics(skill: Path, suite: Path):
    raw = json.loads(suite.read_bytes())
    raw["tasks"][0]["files"] = {"../PRIVATE-PATH": "SECRET"}
    suite.write_text(json.dumps(raw))
    assert "suite" in rejected("try", skill, "--suite", suite).lower()
    with pytest.raises(ValueError, match="Invalid suite") as error:
        load_suite(suite)
    assert "PRIVATE" not in str(error.value)


def test_different_assertions_do_not_make_a_bundled_answer_key_safe(skill, suite):
    content = json.loads(suite.read_text())
    (skill / "evals.json").write_text(json.dumps(content))
    content["tasks"][0]["expect"]["contains"] = ["ANSWER"]
    content["tasks"][0]["prompt"] = "Find    value"
    suite.write_text(json.dumps(content))
    assert "outside" in rejected("try", skill, "--suite", suite)
    assert "outside" in rejected("audit", "--plan", write_plan(skill, suite))
