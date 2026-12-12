"""Offline checks from paired execution to a fresh reader of the saved evidence."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from skillabl8.agent import Arm, Completion
from skillabl8.engine import Experiment, Trial, execute
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import Expectations, Suite, Task


class LocalAgent:
    name = "local"
    version = "1"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        assert (base / "work/.agents/skills/target/SKILL.md").is_file() == (arm == "enabled")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        work = base / "work"
        # Always claim success. Only the actual output distinguishes the two arms.
        enabled = (work / ".agents/skills/target").is_dir()
        if enabled == (model == "a"):
            (work / "out").write_bytes((work / "in").read_bytes())
        return Completion(answer="done", input_tokens=12, output_tokens=None)


@pytest.fixture
def plan(tmp_path: Path) -> Experiment:
    skill = tmp_path / "copy"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: copy\ndescription: Copy input\n---\n")
    tasks = [
        Task(
            id=f"t{i}",
            prompt="Copy in to out",
            files={"in": str(i)},
            expect=Expectations(answer="done", files={"out": str(i)}),
        )
        for i in range(7)
    ]
    return Experiment(
        skill=resolve_skill(str(skill), []),
        suite=Suite(version=1, tasks=tasks),
        agent=LocalAgent.name,
        agent_version=LocalAgent.version,
        models=["a"],
        runs=1,
        timeout=5,
        jobs=2,
    )


@pytest.fixture
def trials(plan: Experiment) -> list[Trial]:
    rows: list[Trial] = []
    asyncio.run(execute(LocalAgent(), plan, rows.append))
    return rows


def test_fresh_reader_regrades_real_files_per_model(tmp_path: Path, plan: Experiment) -> None:
    plan.models.append("b")
    with Store(tmp_path).record(plan) as save:
        asyncio.run(execute(LocalAgent(), plan, save))
    report = Store(tmp_path).report()
    assert report.id == plan.id and report.status == "complete"
    assert report.recorded == report.expected == 28
    assert (report.summaries["a"].wins, report.summaries["b"].losses) == (7, 7)
    assert report.summaries["a"].verdict == "beneficial"
    assert report.summaries["b"].verdict == "harmful"
    assert report.metrics["a"]["enabled"].input_tokens == 12
    assert report.metrics["b"]["baseline"].output_tokens is None


def test_interrupted_after_last_trial_has_no_verdict(
    tmp_path: Path, plan: Experiment, trials: list[Trial]
) -> None:
    with pytest.raises(InterruptedError), Store(tmp_path).record(plan) as save:
        for row in trials:
            save(row)
        raise InterruptedError
    report = Store(tmp_path).report(plan.id)
    assert report.recorded == report.expected
    assert report.status == "incomplete"
    assert report.summaries["a"].verdict == "inconclusive"
    assert report.summaries["a"].p_value is None


@pytest.mark.parametrize("fault", ["missing", "error"])
def test_even_six_wins_are_inconclusive_if_unfinished(
    tmp_path: Path, plan: Experiment, trials: list[Trial], fault: str
) -> None:
    store = Store(tmp_path)
    last = trials.pop()
    with store.record(plan) as save:
        for row in trials:
            save(row)
        if fault == "error":
            save(last.model_copy(update={"passed": None, "error": "agent timed out"}))
    report = store.report(plan.id)
    summary = report.summaries["a"]
    assert report.status == "incomplete" and report.errors
    assert report.recorded == (14 if fault == "error" else 13)
    assert summary.wins == summary.complete_pairs == 6
    assert summary.incomplete_pairs == 1
    assert summary.verdict == "inconclusive" and summary.p_value is None


@pytest.mark.parametrize(
    "change",
    [
        {"answer": "wrong"},
        {"files": {"out": "fabricated"}},
        {"visible": False},
        {"error": "failure"},
        {"repeat": 0},
    ],
)
def test_inconsistent_trial_rejected_even_with_valid_checksum(
    tmp_path: Path, plan: Experiment, trials: list[Trial], change: dict[str, object]
) -> None:
    store = Store(tmp_path)
    with store.record(plan) as save:
        row = next(t for t in trials if t.arm == "enabled")
        save(row.model_copy(update=change))
    with pytest.raises(ValueError):
        store.report()


def test_evidence_cannot_be_duplicated_changed_or_deleted(
    tmp_path: Path, plan: Experiment, trials: list[Trial]
) -> None:
    store = Store(tmp_path)
    with store.record(plan) as save:
        for row in trials:
            save(row)
    path = store.report().evidence
    original = path.read_bytes()
    path.write_bytes(original + original)
    with pytest.raises(ValueError, match="duplicate"):
        store.report()
    path.write_bytes(original.replace(b'"input_tokens":12', b'"input_tokens":99', 1))
    with pytest.raises(ValueError, match="checksum"):
        store.report()
    path.unlink()
    with pytest.raises((FileNotFoundError, ValueError)):
        store.report()


@pytest.mark.parametrize("column", ["id", "created"])
def test_manifest_bound_to_index_row(tmp_path: Path, plan: Experiment, column: str) -> None:
    store = Store(tmp_path)
    with store.record(plan) as save:
        asyncio.run(execute(LocalAgent(), plan, save))
    with closing(sqlite3.connect(store.db)) as db:
        db.execute(f"UPDATE runs SET {column} = ?", ("0" * 32,))
        db.commit()
    with pytest.raises(ValueError):
        store.report("0" * 32 if column == "id" else plan.id)
