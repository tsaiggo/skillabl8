"""End-to-end CLI tests for Phase 3: import, sandbox, and Web workbench export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli
from skillabl8.agent import Arm, Completion
from skillabl8.skills import Skill
from skillabl8.suite import Expectations, SandboxCheck, Suite, Task

runner = CliRunner()


def _skill_dir(root: Path, name: str = "coder") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Fix Python code cleanly.\n---\n# Fix\nBe concise.\n",
        encoding="utf-8",
    )
    return d


class _SandboxStubAgent:
    name = "codex"
    version = "0.114.0"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        work = base / "work"
        enabled = (work / ".agents/skills/target/SKILL.md").is_file()
        if task.id == "c1":
            return Completion(
                answer="OK",
                skill_read="verified" if enabled else "unknown",
                skill_read_evidence="codex_cat" if enabled else None,
            )
        if enabled:
            (work / "calc.py").write_text("VALUE = 42\n", encoding="utf-8")
        return Completion(
            answer="Updated",
            skill_read="verified" if enabled else "unknown",
            skill_read_evidence="codex_cat" if enabled else None,
        )


def test_cli_import_preview_save_and_eval(tmp_path: Path) -> None:
    jl = tmp_path / "external.jsonl"
    jl.write_text(
        "\n".join(
            [
                json.dumps({"id": "t1", "prompt": "Say hi", "expected": "hi"}),
                json.dumps({"id": "c1", "kind": "control", "prompt": "Say ok", "expected": "ok"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    prev = runner.invoke(cli.app, ["import", str(jl)])
    assert prev.exit_code == 0, prev.output
    assert "PREVIEW" in prev.stdout

    out = tmp_path / "frozen.json"
    saved = runner.invoke(
        cli.app, ["import", str(jl), "-o", str(out), "--name", "demo-ext", "--json"]
    )
    assert saved.exit_code == 0, saved.output
    data = json.loads(saved.stdout)
    assert data["mode"] == "saved"
    assert data["source_name"] == "demo-ext"
    assert data["tasks"] == 2
    assert out.is_file()

    bad = runner.invoke(cli.app, ["import", str(jl), "--format", "bogus"])
    assert bad.exit_code == 2


def test_cli_sandbox_status_and_eval_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    st = runner.invoke(cli.app, ["sandbox", "--json"])
    assert st.exit_code == 0, st.output
    info = json.loads(st.stdout)
    assert info["local_available"] is True

    st_term = runner.invoke(cli.app, ["sandbox"])
    assert st_term.exit_code == 0
    assert "Sandbox" in st_term.stdout

    skill_path = _skill_dir(tmp_path)
    suite_file = tmp_path / "cmd_suite.json"
    suite = Suite(
        version=1,
        tasks=[
            Task(
                id="t1",
                kind="target",
                prompt="Set VALUE = 42 in calc.py",
                files={"calc.py": "VALUE = 0\n"},
                expect=Expectations(
                    command=SandboxCheck(
                        run="python3 -c 'import calc; assert calc.VALUE == 42; print(\"PASS\")'",
                        stdout_contains=["PASS"],
                    )
                ),
            ),
            Task(id="c1", kind="control", prompt="Say OK", expect=Expectations(answer="OK")),
        ],
    )
    suite_file.write_text(suite.model_dump_json(indent=2), encoding="utf-8")

    monkeypatch.setattr(cli, "Codex", _SandboxStubAgent)
    monkeypatch.setenv("CODEX_API_KEY", "test-key")
    data_dir = tmp_path / "data"

    # Without --sandbox -> blocked at preflight!
    blocked = runner.invoke(
        cli.app,
        [
            "eval",
            str(skill_path),
            "--suite",
            str(suite_file),
            "-m",
            "gpt-5.4",
            "--data-dir",
            str(data_dir),
        ],
    )
    assert blocked.exit_code == 2

    # With --sandbox local -> passes cleanly!
    ok = runner.invoke(
        cli.app,
        [
            "eval",
            str(skill_path),
            "--suite",
            str(suite_file),
            "-m",
            "gpt-5.4",
            "--sandbox",
            "local",
            "--data-dir",
            str(data_dir),
            "--json",
        ],
    )
    assert ok.exit_code == 0, ok.output
    rep = json.loads(ok.stdout)
    assert rep["status"] == "complete"
    assert rep["assessments"]["gpt-5.4"]["targets"]["delta"] == 1.0


def test_cli_ui_export_static_site_after_demo(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    demo_res = runner.invoke(cli.app, ["demo", "--compare", "--data-dir", str(data_dir), "--json"])
    assert demo_res.exit_code == 0, demo_res.output

    site = tmp_path / "workbench.html"
    ui_res = runner.invoke(
        cli.app,
        ["ui", "--export", str(site), "--data-dir", str(data_dir), "--json"],
    )
    assert ui_res.exit_code == 0, ui_res.output
    payload = json.loads(ui_res.stdout)
    assert payload["mode"] == "exported"
    assert payload["kpis"]["skills_count"] == 1
    assert payload["kpis"]["models_count"] == 3
    assert site.is_file()
    assert "ticket-code" in site.read_text(encoding="utf-8")

    # Non-loopback host is rejected.
    bad_host = runner.invoke(
        cli.app, ["ui", "--host", "0.0.0.0", "--no-open", "--data-dir", str(data_dir)]
    )
    assert bad_host.exit_code == 2
