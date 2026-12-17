"""Experiment --resume, transient retry backoff, --max-tokens cap, and whitespace-tolerant quotes."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from skillabl8 import engine, providers
from skillabl8.agent import Arm, Completion
from skillabl8.engine import Experiment, Trial, execute
from skillabl8.judge_verdict import validate_verdict
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import Expectations, Suite, Task


def _make_plan(tmp_path: Path, n: int = 3) -> Experiment:
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir(exist_ok=True)
    (skill_dir / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo\n---\n")
    tasks = [
        Task(id=f"t{i}", prompt=f"Task {i}", expect=Expectations(answer="ok")) for i in range(n)
    ]
    return Experiment(
        skill=resolve_skill(str(skill_dir), []),
        suite=Suite(version=1, tasks=tasks),
        agent="fixture",
        agent_version="1",
        models=["m1"],
        runs=1,
        timeout=5,
        jobs=1,
    )


def test_transient_timeout_retries_succeed_without_aborting_model(
    tmp_path: Path, monkeypatch
) -> None:
    async def _noop(_s: float) -> None:
        return None

    monkeypatch.setattr(engine.asyncio, "sleep", _noop)
    attempts = 0

    class FlakyAgent:
        name = "fixture"
        version = "1"

        async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
            pass

        async def run(self, base: Path, task: Task, model: str) -> Completion:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise providers.TransientProviderError("HTTP 429")
            if attempts == 2:
                raise TimeoutError("temporary timeout")
            return Completion(answer="ok", input_tokens=10, output_tokens=5)

    plan = _make_plan(tmp_path, n=1)
    saved: list[Trial] = []
    asyncio.run(execute(FlakyAgent(), plan, saved.append, retries=2))
    assert len(saved) == 2
    assert all(t.error is None and t.passed is True for t in saved)
    assert attempts == 4  # 2 transient failures + 1 success for arm 1, 1 success for arm 2


def test_store_load_for_resume_reuses_completed_arms_and_finishes_missing(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path, n=3)
    store = Store(tmp_path / "records")
    calls: list[tuple[str, str]] = []

    class FailOnSecondTask:
        name = "fixture"
        version = "1"

        async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
            pass

        async def run(self, base: Path, task: Task, model: str) -> Completion:
            arm = "enabled" if (base / "work/.agents/skills/target").is_dir() else "baseline"
            calls.append((task.id, arm))
            if task.id == "t1":
                raise TimeoutError("transient drop")
            return Completion(answer="ok", input_tokens=15, output_tokens=5)

    with store.record(plan) as save:
        asyncio.run(execute(FailOnSecondTask(), plan, save))
    first_report = store.report(plan.id)
    assert first_report.status == "incomplete"
    assert first_report.recorded == 3  # t0 (2 arms) + t1 failed arm (1)

    loaded_plan, existing = store.load_for_resume(plan.id)
    assert loaded_plan.id == plan.id
    assert len(existing) == 2  # only successful t0 baseline + enabled kept

    calls.clear()

    class HealthyAgent(FailOnSecondTask):
        async def run(self, base: Path, task: Task, model: str) -> Completion:
            arm = "enabled" if (base / "work/.agents/skills/target").is_dir() else "baseline"
            calls.append((task.id, arm))
            return Completion(answer="ok", input_tokens=15, output_tokens=5)

    resumed_plan = Experiment(
        **loaded_plan.model_dump(exclude={"id", "created", "resumed_from"}),
        resumed_from=loaded_plan.id,
    )
    with store.record(resumed_plan) as save:
        asyncio.run(execute(HealthyAgent(), resumed_plan, save, existing=existing))

    # Only t1 and t2 ran (4 agent calls); t0 was reused from existing trials!
    assert len(calls) == 4
    assert all(tid != "t0" for tid, _ in calls)
    done = store.report(resumed_plan.id)
    assert done.status == "complete" and done.recorded == 6
    # Complete run cannot be resumed again.
    with pytest.raises(ValueError, match="already complete"):
        store.load_for_resume(resumed_plan.id)


def test_max_tokens_cap_stops_launching_new_pairs_cleanly(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path, n=4)
    calls = 0

    class ExpensiveAgent:
        name = "fixture"
        version = "1"

        async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
            pass

        async def run(self, base: Path, task: Task, model: str) -> Completion:
            nonlocal calls
            calls += 1
            return Completion(answer="ok", input_tokens=60, output_tokens=40)

    saved: list[Trial] = []
    # Pair 1 spends 200 tokens (2 arms * 100), hitting max_tokens=150 before pair 2 starts.
    asyncio.run(execute(ExpensiveAgent(), plan, saved.append, max_tokens=150))
    assert calls == 2 and len(saved) == 2
    assert all(t.error is None for t in saved)


def test_judge_quote_validation_normalizes_whitespace_but_blocks_hallucination() -> None:
    answer_a = "Dear Jo,\nWe received   your lens on Monday.\nUpdate by Friday."
    answer_b = "Wrong answer."
    raw = {
        "A": [
            {
                "index": 1,
                "verdict": "pass",
                "reason": "Mentions Monday lens receipt.",
                "evidence": "Dear Jo, We received your lens on Monday.",
            }
        ],
        "B": [{"index": 1, "verdict": "fail", "reason": "Missing details.", "evidence": ""}],
    }
    assert validate_verdict(raw, ["Keep Monday lens fact."], answer_a, answer_b)

    # Skipping words in the middle (non-contiguous) is still rejected!
    raw["A"][0]["evidence"] = "Dear Jo, Update by Friday."
    with pytest.raises(ValueError):
        validate_verdict(raw, ["Keep Monday lens fact."], answer_a, answer_b)
