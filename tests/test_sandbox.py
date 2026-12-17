"""Tests for Layer 2 opt-in execution sandbox (Docker hardening, local isolation, capture_html)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from skillabl8.agent import Arm, Completion
from skillabl8.engine import Experiment, execute, preflight
from skillabl8.evidence import classify_tasks
from skillabl8.sandbox import (
    docker_command,
    require_sandbox,
    run_sandbox_check,
    sandbox_status,
)
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import Expectations, SandboxCheck, Suite, Task


def _skill(root: Path, name: str = "coder") -> Skill:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Fix Python bugs and run tests.\n---\n# Fix\nWrite clean code.\n",
        encoding="utf-8",
    )
    return resolve_skill(str(d), [])


def _cmd_suite() -> Suite:
    return Suite(
        version=1,
        tasks=[
            Task(
                id="fix-math",
                kind="target",
                prompt="Fix add(a, b) in math_util.py so test_math.py passes.",
                files={
                    "math_util.py": "def add(a, b):\n    return a - b\n",
                    "test_math.py": "from math_util import add\nassert add(2, 3) == 5\nprint('ALL_OK')\n",
                },
                expect=Expectations(
                    command=SandboxCheck(
                        run="python3 test_math.py",
                        stdout_contains=["ALL_OK"],
                        timeout=20,
                    )
                ),
            ),
            Task(
                id="ctrl-echo",
                kind="control",
                prompt="Return only YES.",
                expect=Expectations(answer="YES"),
            ),
        ],
    )


class _FixerAgent:
    name = "codex"
    version = "0.114.0"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        work = base / "work"
        enabled = (work / ".agents/skills/target/SKILL.md").is_file()
        if task.id == "ctrl-echo":
            return Completion(
                answer="YES",
                skill_read="verified" if enabled else "unknown",
                skill_read_evidence="codex_cat" if enabled else None,
            )
        if enabled:
            (work / "math_util.py").write_text(
                "def add(a, b):\n    return a + b\n", encoding="utf-8"
            )
        return Completion(
            answer="Done",
            skill_read="verified" if enabled else "unknown",
            skill_read_evidence="codex_cat" if enabled else None,
        )


def test_require_sandbox_blocks_off_mode_and_validates_docker_flags(tmp_path: Path) -> None:
    suite = _cmd_suite()
    with pytest.raises(ValueError, match="--sandbox docker"):
        require_sandbox(suite, "off")
    # Local mode is always allowed when explicitly opted in.
    require_sandbox(suite, "local")

    # Hardened Docker flags check.
    cmd, image = docker_command(tmp_path, SandboxCheck(run="pytest -q", image="python:3.13-slim"))
    assert image == "python:3.13-slim"
    assert "--network=none" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert "--read-only" in cmd
    assert "--pids-limit=128" in cmd

    # Rejects unsafe Docker image names.
    with pytest.raises(ValueError, match="Invalid sandbox Docker image"):
        docker_command(tmp_path, SandboxCheck(run="true", image="bad image; rm -rf /"))

    status = sandbox_status()
    assert status["local_available"] is True
    assert "docker_available" in status


def test_local_sandbox_strips_secrets_and_excludes_staged_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-super-secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anth-super-secret")
    work = tmp_path / "work"
    (work / ".agents/skills/target").mkdir(parents=True)
    (work / ".agents/skills/target/SKILL.md").write_text("SECRET_SKILL", encoding="utf-8")
    (work / "dist").mkdir()
    (work / "dist/index.html").write_text(
        "<html><body><h1>Built</h1></body></html>", encoding="utf-8"
    )

    check = SandboxCheck(
        run='test -z "$OPENAI_API_KEY" && test -z "$ANTHROPIC_API_KEY" && test ! -d .agents && echo CLEAN',
        stdout_contains=["CLEAN"],
        capture_html="dist/index.html",
        timeout=15,
    )
    res = asyncio.run(run_sandbox_check(work, check, mode="local"))
    assert res.passed is True
    assert res.exit_code == 0
    assert res.stdout_matched is True
    assert res.captured_html == "<html><body><h1>Built</h1></body></html>"


def test_local_sandbox_handles_timeout_and_failure(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    fail_res = asyncio.run(
        run_sandbox_check(work, SandboxCheck(run="exit 3", exit_code=0, timeout=10), mode="local")
    )
    assert fail_res.passed is False
    assert fail_res.exit_code == 3

    timeout_res = asyncio.run(
        run_sandbox_check(work, SandboxCheck(run="sleep 5", timeout=1), mode="local")
    )
    assert timeout_res.passed is False
    assert timeout_res.timed_out is True
    assert timeout_res.exit_code is None


def test_sandbox_end_to_end_execute_and_offline_store_verification(tmp_path: Path) -> None:
    skill = _skill(tmp_path)
    suite = _cmd_suite()
    agent = _FixerAgent()

    # Preflight blocks without explicit --sandbox opt-in.
    with pytest.raises(ValueError, match="--sandbox"):
        asyncio.run(preflight(agent, skill, suite, sandbox="off"))

    asyncio.run(preflight(agent, skill, suite, sandbox="local"))
    plan = Experiment(
        purpose="audit",
        skill=skill,
        suite=suite,
        suite_source="manual",
        task_evidence=classify_tasks(skill, suite),
        agent="codex",
        agent_version="0.114.0",
        models=["gpt-5.4"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    store = Store(tmp_path / "data")
    with store.record(plan) as save:
        asyncio.run(execute(agent, plan, save, sandbox="local"))

    # Offline report re-verifies sandbox evidence without re-running the command!
    report = store.report(plan.id)
    assert report.status == "complete"
    assert report.assessments["gpt-5.4"].targets.baseline_rate == 0.0
    assert report.assessments["gpt-5.4"].targets.enabled_rate == 1.0
    assert report.assessments["gpt-5.4"].targets.delta == 1.0
