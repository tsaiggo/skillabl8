"""Tests for skill v1 -> v2 comparison engine and 3-arm shared-baseline execution."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path

import pytest

from skillabl8.agent import Arm, Completion, SkillRead
from skillabl8.compare import (
    compare_runs,
    execute_compare,
    preflight_compare,
    prepare_compare_plans,
)
from skillabl8.engine import Experiment
from skillabl8.evidence import classify_tasks
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import (
    BenchmarkRubric,
    Expectations,
    Generation,
    Suite,
    Task,
)


def _skill(root: Path, folder_name: str, name: str, body: str) -> Skill:
    folder = root / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Route support items cleanly.\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return resolve_skill(str(folder), [])


def _objective_suite(n_targets: int = 6) -> Suite:
    tasks = [
        Task(
            id=f"t{i}",
            kind="target",
            prompt=f"Solve target case {i}. Return exact answer.",
            expect=Expectations(answer=f"OK-{i}"),
        )
        for i in range(1, n_targets + 1)
    ]
    tasks.append(
        Task(
            id="c1",
            kind="control",
            prompt="Return exact control token CTRL-1.",
            expect=Expectations(answer="CTRL-1"),
        )
    )
    return Suite(version=1, tasks=tasks)


class _TripletAgent:
    name = "codex"
    version = "0.114.0"

    def __init__(
        self,
        *,
        base_pass: set[str],
        v1_pass: set[str],
        v2_pass: set[str],
        v1_read: SkillRead = "verified",
        v2_read: SkillRead = "verified",
        v1_tokens: int = 200,
        v2_tokens: int = 200,
    ):
        self.base_pass = base_pass
        self.v1_pass = v1_pass
        self.v2_pass = v2_pass
        self.v1_read: SkillRead = v1_read
        self.v2_read: SkillRead = v2_read
        self.v1_tokens = v1_tokens
        self.v2_tokens = v2_tokens
        self.calls: Counter[str] = Counter()

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        manifest = base / "work/.agents/skills/target/SKILL.md"
        if not manifest.is_file():
            self.calls["baseline"] += 1
            ok = task.id in self.base_pass
            return Completion(
                answer=(task.expect.answer or "PASS") if ok else "WRONG",
                skill_read="unknown",
                input_tokens=100,
                output_tokens=50,
            )
        text = manifest.read_text(encoding="utf-8")
        is_v2 = "VERSION_TWO" in text
        read: SkillRead
        if is_v2:
            self.calls["v2"] += 1
            ok = task.id in self.v2_pass
            read = self.v2_read
            toks = self.v2_tokens
        else:
            self.calls["v1"] += 1
            ok = task.id in self.v1_pass
            read = self.v1_read
            toks = self.v1_tokens
        return Completion(
            answer=(task.expect.answer or "PASS") if ok else "WRONG",
            skill_read=read,
            skill_read_evidence="codex_cat" if read in ("verified", "partial") else None,
            input_tokens=toks,
            output_tokens=50,
        )


def _make_plans(
    v1: Skill, v2: Skill, suite: Suite, models: list[str]
) -> tuple[Experiment, Experiment]:
    p1 = Experiment(
        purpose="audit",
        skill=v1,
        suite=suite,
        suite_source="manual",
        task_evidence=classify_tasks(v1, suite),
        agent="codex",
        agent_version="0.114.0",
        models=models,
        runs=1,
        timeout=30,
        jobs=2,
    )
    p2 = Experiment(
        purpose="audit",
        skill=v2,
        suite=suite,
        suite_source="manual",
        task_evidence=classify_tasks(v2, suite),
        agent="codex",
        agent_version="0.114.0",
        models=models,
        runs=1,
        timeout=30,
        jobs=2,
    )
    return p1, p2


def test_execute_compare_shares_baseline_and_ships_v2(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE\nOld heuristic.")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO\nImproved heuristic.")
    suite = _objective_suite(6)
    targets = {f"t{i}" for i in range(1, 7)}
    agent = _TripletAgent(
        base_pass={"c1"},
        v1_pass={"c1"},
        v2_pass=targets | {"c1"},
    )
    store = Store(tmp_path / "data")
    p1, p2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(preflight_compare(agent, v1, v2, suite))
    asyncio.run(execute_compare(agent, p1, p2, store))

    # 7 tasks x 1 model x 1 run -> 7 baseline calls (NOT 14!), 7 v1 calls, 7 v2 calls.
    assert agent.calls == {"baseline": 7, "v1": 7, "v2": 7}

    rep = compare_runs(store, p1.id, p2.id)
    assert rep.status == "complete"
    assert rep.shared_baseline is True
    assert rep.identical_skills is False
    cmp = rep.comparisons["gpt-5.4"]
    assert cmp.action == "ship_v2"
    assert cmp.confidence == "high"
    assert cmp.baseline_rate == 0.0
    assert cmp.v1_rate == 0.0
    assert cmp.v2_rate == 1.0
    assert cmp.v2_vs_v1_delta == 1.0
    assert cmp.v2_vs_v1_p_value is not None and cmp.v2_vs_v1_p_value < 0.05
    assert sorted(cmp.improved_tasks) == sorted(targets)
    assert cmp.regressed_tasks == []
    assert cmp.control_regressions == []


def test_compare_keeps_v1_when_v2_regresses(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE\nSolid rules.")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO\nBroken rewrite.")
    suite = _objective_suite(6)
    targets = {f"t{i}" for i in range(1, 7)}
    agent = _TripletAgent(
        base_pass={"c1"},
        v1_pass=targets | {"c1"},
        v2_pass={"c1"},
    )
    store = Store(tmp_path / "data")
    p1, p2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(execute_compare(agent, p1, p2, store))

    rep = compare_runs(store, p1.id, p2.id)
    cmp = rep.comparisons["gpt-5.4"]
    assert cmp.action == "keep_v1"
    assert cmp.confidence == "high"
    assert cmp.v2_vs_v1_delta == -1.0
    assert len(cmp.regressed_tasks) == 6


def test_compare_retires_both_when_baseline_already_solves_natively(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO")
    suite = _objective_suite(6)
    all_ids = {f"t{i}" for i in range(1, 7)} | {"c1"}
    agent = _TripletAgent(base_pass=all_ids, v1_pass=all_ids, v2_pass=all_ids)
    store = Store(tmp_path / "data")
    p1, p2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(execute_compare(agent, p1, p2, store))

    rep = compare_runs(store, p1.id, p2.id)
    cmp = rep.comparisons["gpt-5.4"]
    assert cmp.action == "retire_both"
    assert cmp.v1_action == "retire"
    assert cmp.v2_action == "retire"


def test_compare_blocks_ship_v2_on_control_regression_or_trigger_drop(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO")
    suite = _objective_suite(6)
    targets = {f"t{i}" for i in range(1, 7)}

    # Case 1: v2 improves all targets, but breaks control c1.
    store1 = Store(tmp_path / "d1")
    p1, p2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(
        execute_compare(
            _TripletAgent(base_pass={"c1"}, v1_pass={"c1"}, v2_pass=targets), p1, p2, store1
        )
    )
    rep1 = compare_runs(store1, p1.id, p2.id)
    cmp1 = rep1.comparisons["gpt-5.4"]
    assert cmp1.action == "review"
    assert cmp1.control_regressions == ["c1"]

    # Case 2: v2 improves all targets, but skill was not triggered (not_observed).
    store2 = Store(tmp_path / "d2")
    q1, q2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(
        execute_compare(
            _TripletAgent(
                base_pass={"c1"},
                v1_pass={"c1"},
                v2_pass=targets | {"c1"},
                v1_read="verified",
                v2_read="not_observed",
            ),
            q1,
            q2,
            store2,
        )
    )
    rep2 = compare_runs(store2, q1.id, q2.id)
    cmp2 = rep2.comparisons["gpt-5.4"]
    assert cmp2.action == "review"
    assert cmp2.read_rate_v1 == 1.0
    assert cmp2.read_rate_v2 == 0.0
    assert "dropped" in cmp2.reason


def test_compare_reports_token_savings_on_quality_tie(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE\nVery verbose instructions.")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO\nTrimmed concise instructions.")
    suite = _objective_suite(6)
    targets = {f"t{i}" for i in range(1, 7)}
    agent = _TripletAgent(
        base_pass={"c1"},
        v1_pass=targets | {"c1"},
        v2_pass=targets | {"c1"},
        v1_tokens=500,
        v2_tokens=200,
    )
    store = Store(tmp_path / "data")
    p1, p2 = _make_plans(v1, v2, suite, ["gpt-5.4"])
    asyncio.run(execute_compare(agent, p1, p2, store))

    rep = compare_runs(store, p1.id, p2.id)
    cmp = rep.comparisons["gpt-5.4"]
    assert cmp.action == "review"
    assert cmp.v2_vs_v1_delta == 0.0
    assert cmp.tokens_delta_v2_vs_v1 == -300.0
    assert "lower token usage" in cmp.reason


def test_compare_validation_errors_and_identical_skill_warning(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "router", "VERSION_ONE")
    v2 = _skill(tmp_path, "v2", "router", "VERSION_TWO")
    s1 = _objective_suite(6)
    s2 = _objective_suite(7)
    store = Store(tmp_path / "data")
    p1, _ = _make_plans(v1, v2, s1, ["gpt-5.4"])
    _, p2_diff_suite = _make_plans(v1, v2, s2, ["gpt-5.4"])
    agent = _TripletAgent(base_pass={"c1"}, v1_pass={"c1"}, v2_pass={"c1"})

    from skillabl8.engine import execute

    with store.record(p1) as save:
        asyncio.run(execute(agent, p1, save))
    with store.record(p2_diff_suite) as save:
        asyncio.run(execute(agent, p2_diff_suite, save))

    with pytest.raises(ValueError, match="two distinct run IDs"):
        compare_runs(store, p1.id, p1.id)
    with pytest.raises(ValueError, match="different suites"):
        compare_runs(store, p1.id, p2_diff_suite.id)

    # Identical skill SHA-256 produces a warning.
    p1_dup, p1_dup2 = _make_plans(v1, v1, s1, ["gpt-5.4"])
    asyncio.run(execute_compare(agent, p1_dup, p1_dup2, store))
    rep = compare_runs(store, p1_dup.id, p1_dup2.id)
    assert rep.identical_skills is True
    assert any("identical skill SHA-256" in w for w in rep.warnings)


def test_compare_blind_reviewed_universal_runs(tmp_path: Path) -> None:
    v1 = _skill(tmp_path, "v1", "writer", "VERSION_ONE")
    v2 = _skill(tmp_path, "v2", "writer", "VERSION_TWO")
    tasks = [
        Task(
            id=f"abl8g-u{i}-fam{i}",
            kind="qualitative",
            prompt=f"Write memo #{i} clearly.",
            expect=Expectations(manual=True),
        )
        for i in range(1, 7)
    ]
    tasks.append(
        Task(
            id="abl8g-uc1-ctrl",
            kind="qualitative",
            prompt="Return exact code C-1.",
            expect=Expectations(manual=True),
        )
    )
    rubrics = {
        **{
            f"abl8g-u{i}-fam{i}": BenchmarkRubric(criteria=["Clear and concise."], control=False)
            for i in range(1, 7)
        },
        "abl8g-uc1-ctrl": BenchmarkRubric(criteria=["Exact code preserved."], control=True),
    }
    meta = Generation(
        profile="universal",
        oracle="blind_rubric",
        families={f"abl8g-u{i}-fam{i}": f"fam{i}" for i in range(1, 7)},
        seed=1,
        skill_sha256=v2.sha256,
        generator_model="anthropic:claude-sonnet-4-5",
        resolved_model="claude-sonnet-4-5-20250929",
        checked_inputs=0,
        faulty_outputs=0,
        rubrics=rubrics,
        blinded_from=["skill_body", "examples", "bundled_evals"],
        checksum="0" * 64,
    )
    meta.checksum = meta.signature(tasks)
    suite = Suite(version=1, tasks=tasks, generation=meta)

    class _QualAgent:
        name = "codex"
        version = "0.114.0"

        async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
            return None

        async def run(self, base: Path, task: Task, model: str) -> Completion:
            m = base / "work/.agents/skills/target/SKILL.md"
            if not m.is_file():
                return Completion(answer=f"BASE {task.id}", skill_read="unknown")
            tag = "V2_GREAT" if "VERSION_TWO" in m.read_text(encoding="utf-8") else "V1_WEAK"
            return Completion(
                answer=f"{tag} {task.id}",
                skill_read="verified",
                skill_read_evidence="codex_cat",
            )

    store = Store(tmp_path / "data")
    p1, p2, _ = prepare_compare_plans(
        v1,
        v2,
        suite=suite,
        models=["gpt-5.4"],
        agent_name="codex",
        agent_version="0.114.0",
    )
    asyncio.run(execute_compare(_QualAgent(), p1, p2, store))

    # Ungraded -> review
    ungraded = compare_runs(store, p1.id, p2.id)
    assert ungraded.comparisons["gpt-5.4"].action == "review"

    # Grade v1 (targets fail, control passes) and v2 (targets pass, control passes)
    r1 = tmp_path / "r1.json"
    r2 = tmp_path / "r2.json"
    store.report(p1.id, review_out=r1)
    store.report(p2.id, review_out=r2)

    def _fill(path: Path, pass_token: str) -> Path:
        data = json.loads(path.read_text(encoding="utf-8"))
        for pair in data["pairs"]:
            ctrl = "C-1" in pair["prompt"]
            for side in ("A", "B"):
                pair[side]["passed"] = True if ctrl else (pass_token in pair[side]["answer"])
        out = path.with_suffix(".done.json")
        out.write_text(json.dumps(data), encoding="utf-8")
        return out

    d1 = _fill(r1, "V2_GREAT")  # v1 has no V2_GREAT -> baseline & v1 fail targets
    d2 = _fill(r2, "V2_GREAT")  # v2 has V2_GREAT -> v2 passes targets
    graded = compare_runs(store, p1.id, p2.id, review_v1=d1, review_v2=d2)
    cmp = graded.comparisons["gpt-5.4"]
    assert cmp.action == "ship_v2"
    assert cmp.confidence == "medium"
    assert cmp.evidence_basis == "human_review"
    assert cmp.v2_vs_v1_delta == 1.0
