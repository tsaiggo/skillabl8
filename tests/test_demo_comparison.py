import asyncio
from pathlib import Path

from skillabl8.demo import comparison
from skillabl8.engine import execute, preflight
from skillabl8.store import Store


def test_comparison_grades_three_distinct_model_effects(tmp_path: Path):
    agent, plan = comparison()
    assert plan.agent == agent.name == "demo"
    assert len(plan.suite.tasks) == 12 and plan.runs == 3
    store = Store(tmp_path)
    asyncio.run(preflight(agent, plan.skill))
    with store.record(plan) as save:
        asyncio.run(execute(agent, plan, save))
    report = store.report(plan.id)
    assert report.recorded == report.expected == 216 and not report.errors
    assert {
        name: (s.verdict, s.task_wins, s.task_losses, s.task_ties)
        for name, s in report.summaries.items()
    } == {
        "atlas-v1": ("beneficial", 8, 0, 4),
        "atlas-v2": ("inconclusive", 4, 3, 5),
        "atlas-mini": ("harmful", 0, 8, 4),
    }
    assert all(s.complete_pairs == 36 for s in report.summaries.values())
    assert len({m["enabled"].input_tokens for m in report.metrics.values()}) == 3
    assert report.metrics["atlas-v1"]["enabled"].output_tokens == 46


def test_comparison_replays_answers_even_if_grading_rule_changes(tmp_path: Path):
    agent, plan = comparison()
    task = plan.suite.tasks[0]
    task.expect.answer = "not-a-queue"
    replies = [asyncio.run(agent.run(tmp_path, task, "atlas-v1")).answer for _ in range(3)]
    assert replies == ["BILLING"] * 3
