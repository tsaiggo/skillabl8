"""Tests for local Web evaluation workbench server and standalone static matrix exporter."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from skillabl8.agent import Arm, Completion
from skillabl8.compare import execute_compare, prepare_compare_plans
from skillabl8.engine import Experiment, execute
from skillabl8.evidence import classify_tasks
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import BenchmarkRubric, Expectations, Generation, Suite, Task
from skillabl8.workbench import (
    build_snapshot,
    create_workbench_server,
    export_workbench_html,
)


def _skill(root: Path, folder: str, name: str, body: str) -> Skill:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Test workbench skill.\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return resolve_skill(str(d), [])


def _obj_suite(n: int = 6) -> Suite:
    tasks = [
        Task(
            id=f"t{i}",
            kind="target",
            prompt=f"PRIVATE_PROMPT_TOKEN_{i}",
            expect=Expectations(answer=f"OK-{i}"),
        )
        for i in range(1, n + 1)
    ]
    tasks.append(
        Task(
            id="c1",
            kind="control",
            prompt="PRIVATE_CTRL_PROMPT",
            expect=Expectations(answer="CTRL"),
        )
    )
    return Suite(version=1, tasks=tasks)


def _blind_suite(skill: Skill) -> Suite:
    tasks = [
        Task(
            id=f"abl8g-u{i}-f{i}",
            kind="qualitative",
            prompt=f"Write clear summary #{i}.",
            expect=Expectations(manual=True),
        )
        for i in range(1, 7)
    ]
    tasks.append(
        Task(
            id="abl8g-uc1-ctrl",
            kind="qualitative",
            prompt="Return exact ID X-1.",
            expect=Expectations(manual=True),
        )
    )
    rubrics = {
        **{
            f"abl8g-u{i}-f{i}": BenchmarkRubric(criteria=["Clear and concise."], control=False)
            for i in range(1, 7)
        },
        "abl8g-uc1-ctrl": BenchmarkRubric(criteria=["Exact X-1 returned."], control=True),
    }
    meta = Generation(
        profile="universal",
        oracle="blind_rubric",
        families={f"abl8g-u{i}-f{i}": f"f{i}" for i in range(1, 7)},
        seed=1,
        skill_sha256=skill.sha256,
        generator_model="anthropic:claude-sonnet-4-5",
        resolved_model="claude-sonnet-4-5-20250929",
        checked_inputs=0,
        faulty_outputs=0,
        rubrics=rubrics,
        blinded_from=["skill_body", "examples", "bundled_evals"],
        checksum="0" * 64,
    )
    meta.checksum = meta.signature(tasks)
    return Suite(version=1, tasks=tasks, generation=meta)


class _MatrixAgent:
    name = "codex"
    version = "0.114.0"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        m = base / "work/.agents/skills/target/SKILL.md"
        if not m.is_file():
            # On model-new, baseline passes everything (internalized!). On model-old, fails targets.
            if model == "model-new" or task.kind == "control":
                ans = task.expect.answer or "BASE_OK"
            else:
                ans = "PRIVATE_RAW_WRONG_ANSWER"
            return Completion(answer=ans, skill_read="unknown", input_tokens=100, output_tokens=50)
        body = m.read_text(encoding="utf-8")
        if task.kind == "qualitative":
            ans = "BLIND_ENABLED_WIN" if "BLIND_SKILL" in body else "BLIND_BASE"
            return Completion(
                answer=ans,
                skill_read="verified",
                skill_read_evidence="codex_cat",
                input_tokens=120,
                output_tokens=60,
            )
        if "V1_WEAK" in body and task.kind == "target":
            ans = "PRIVATE_RAW_V1_FAIL"
        else:
            ans = task.expect.answer or "OK"
        return Completion(
            answer=ans,
            skill_read="verified",
            skill_read_evidence="codex_cat",
            input_tokens=140,
            output_tokens=50,
        )


def test_workbench_snapshot_matrix_and_static_export_privacy(tmp_path: Path) -> None:
    store = Store(tmp_path / "data")
    v1 = _skill(tmp_path, "v1", "router", "V1_WEAK")
    v2 = _skill(tmp_path, "v2", "router", "V2_STRONG")
    suite = _obj_suite(6)
    p1, p2, _ = prepare_compare_plans(
        v1,
        v2,
        suite=suite,
        models=["model-old", "model-new"],
        agent_name="codex",
        agent_version="0.114.0",
    )
    asyncio.run(execute_compare(_MatrixAgent(), p1, p2, store))

    snap = build_snapshot(store, include_environment=True)
    kpis = snap["kpis"]
    assert isinstance(kpis, dict)
    assert kpis["skills_count"] == 1
    assert kpis["models_count"] == 2
    assert kpis["keep_cells"] == 1  # model-old -> keep (v2)
    assert kpis["retire_cells"] == 1  # model-new -> retire (internalized!)
    assert len(snap["compare_candidates"]) == 1  # type: ignore[arg-type]
    assert len(snap["precomputed_compares"]) == 1  # type: ignore[arg-type]

    # Export static site HTML and verify strict privacy allowlist.
    out = export_workbench_html(store, tmp_path / "leaderboard.html")
    html = out.read_text(encoding="utf-8")
    assert "PRIVATE_PROMPT_TOKEN" not in html
    assert "PRIVATE_RAW_WRONG_ANSWER" not in html
    assert "PRIVATE_RAW_V1_FAIL" not in html
    assert str(tmp_path) not in html
    assert '"environment"' not in html
    assert "router" in html
    assert "model-new" in html


def test_workbench_server_loopback_guard_and_live_blind_review_api(tmp_path: Path) -> None:
    store = Store(tmp_path / "data")
    with pytest.raises(ValueError, match="localhost / 127.0.0.1"):
        create_workbench_server(store, host="0.0.0.0", port=0)

    # Populate both a compare pair and a blind universal run.
    v1 = _skill(tmp_path, "v1", "router", "V1_WEAK")
    v2 = _skill(tmp_path, "v2", "router", "V2_STRONG")
    p1, p2, _ = prepare_compare_plans(
        v1,
        v2,
        suite=_obj_suite(6),
        models=["model-old"],
        agent_name="codex",
        agent_version="0.114.0",
    )
    asyncio.run(execute_compare(_MatrixAgent(), p1, p2, store))

    blind_sk = _skill(tmp_path, "writer", "writer", "BLIND_SKILL")
    bsuite = _blind_suite(blind_sk)
    bplan = Experiment(
        purpose="audit",
        skill=blind_sk,
        suite=bsuite,
        suite_source="generated",
        task_evidence=classify_tasks(blind_sk, bsuite),
        agent="codex",
        agent_version="0.114.0",
        models=["gpt-5.4"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    with store.record(bplan) as save:
        asyncio.run(execute(_MatrixAgent(), bplan, save))

    server = create_workbench_server(store, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        # 1. GET /
        with urllib.request.urlopen(f"{base_url}/") as resp:
            assert resp.status == 200
            assert "default-src 'none'" in resp.headers.get("Content-Security-Policy", "")
            assert "SkillAbl8" in resp.read().decode("utf-8")

        # 2. GET /api/compare
        with urllib.request.urlopen(
            f"{base_url}/api/compare?from_run={p1.id}&to_run={p2.id}"
        ) as resp:
            cmp_data = json.loads(resp.read().decode("utf-8"))
            assert cmp_data["comparisons"]["model-old"]["action"] == "ship_v2"

        # 3. GET /api/review/pairs -> blind A/B pairs
        with urllib.request.urlopen(f"{base_url}/api/review/pairs?run_id={bplan.id}") as resp:
            rev = json.loads(resp.read().decode("utf-8"))
            assert len(rev["pairs"]) == 7

        # 4. POST /api/review/apply -> saves 0600 review and upgrades matrix cell to keep!
        marks = {}
        for pair in rev["pairs"]:
            is_ctrl = "X-1" in pair["prompt"]
            marks[pair["pair_id"]] = {
                "A": True if is_ctrl else ("BLIND_ENABLED_WIN" in pair["A"]["answer"]),
                "B": True if is_ctrl else ("BLIND_ENABLED_WIN" in pair["B"]["answer"]),
            }
        req = urllib.request.Request(
            f"{base_url}/api/review/apply",
            data=json.dumps({"run_id": bplan.id, "marks": marks}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            applied = json.loads(resp.read().decode("utf-8"))
            assert applied["saved"] is True
            cell = applied["snapshot"]["matrix"]["writer"]["gpt-5.4"]
            assert cell["action"] == "keep"
            assert cell["evidence_basis"] == "human_review"
            assert cell["confidence"] == "medium"

        saved_review = store.root / bplan.id / "workbench_review.json"
        assert saved_review.is_file()
        assert (saved_review.stat().st_mode & 0o777) == 0o600
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
