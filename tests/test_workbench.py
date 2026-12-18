"""Tests for local Web evaluation workbench server and standalone static matrix exporter."""

from __future__ import annotations

import asyncio
import json
import threading
import time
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


class _GateAgent:
    name = "codex"
    version = "0.114.0"

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.entered = threading.Event()
        self._inner = _MatrixAgent()

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        self.entered.set()
        await asyncio.to_thread(self.gate.wait, 8)
        return await self._inner.run(base, task, model)


def _request(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="GET" if payload is None else "POST")
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def test_workbench_check_requires_confirm_then_reports_progress(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    skill = _skill(root, "csv-helper", "csv-helper", "Keep every field as text.")
    (root / "csv-helper" / "SKILL.md").write_text(
        "---\nname: csv-helper\ndescription: Convert CSV files to JSON.\n---\n\n"
        "Keep every field as text.\n",
        encoding="utf-8",
    )
    skill = resolve_skill(str(root / "csv-helper"), [root])
    store = Store(tmp_path / "data")
    gate = _GateAgent()
    server = create_workbench_server(
        store,
        host="127.0.0.1",
        port=0,
        skill_roots=[root],
        agent_factory=lambda _kind: gate,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        status, listed = _request(f"{base}/api/skills")
        assert status == 200
        assert listed["skills"][0]["name"] == "csv-helper"
        assert listed["skills"][0]["track"] == "knowledge"
        assert listed["skills"][0]["path"] == str(skill.path)

        status, preview = _request(
            f"{base}/api/runs/preview",
            {"skill": str(skill.path), "benchmark": "auto", "models": ["gpt-5.4"], "runs": 1},
        )
        assert status == 200, preview
        assert preview["ready"] is True
        assert preview["tasks"] == 7
        assert preview["trials"] == 14
        assert "Convert this CSV" not in json.dumps(preview)

        status, denied = _request(
            f"{base}/api/runs",
            {
                "skill": str(skill.path),
                "benchmark": "auto",
                "models": ["gpt-5.4"],
                "runs": 1,
                "confirm": False,
                "trials": preview["trials"],
            },
        )
        assert status == 400
        assert "confirm" in denied["error"].lower()

        status, mismatch = _request(
            f"{base}/api/runs",
            {
                "skill": str(skill.path),
                "models": ["gpt-5.4"],
                "runs": 1,
                "confirm": True,
                "trials": 1,
            },
        )
        assert status == 400

        status, started = _request(
            f"{base}/api/runs",
            {
                "skill": str(skill.path),
                "benchmark": "auto",
                "models": ["gpt-5.4"],
                "runs": 1,
                "agent": "codex",
                "confirm": True,
                "trials": preview["trials"],
            },
        )
        assert status == 200, started
        assert started["state"] == "running"
        assert gate.entered.wait(8)
        status, active = _request(f"{base}/api/runs/active")
        assert active["state"] == "running"
        assert active["completed"] == 0
        status, busy = _request(
            f"{base}/api/runs",
            {
                "skill": str(skill.path),
                "models": ["gpt-5.4"],
                "runs": 1,
                "confirm": True,
                "trials": preview["trials"],
            },
        )
        assert status == 409
        gate.gate.set()
        deadline = time.time() + 8
        finished = active
        while time.time() < deadline:
            status, finished = _request(f"{base}/api/runs/active")
            if finished["state"] == "complete":
                break
            time.sleep(0.05)
        assert finished["state"] == "complete"
        assert finished["completed"] == 14
        snap = build_snapshot(store, include_environment=False)
        matrix = snap["matrix"]
        assert isinstance(matrix, dict)
        assert "csv-helper" in matrix
        page = export_workbench_html(store, tmp_path / "board.html").read_text(encoding="utf-8")
        assert str(skill.path) not in page
        assert "Convert this CSV" not in page
        assert "Keep every field as text" not in page
        with urllib.request.urlopen(f"{base}/") as resp:
            live = resp.read().decode()
        assert str(skill.path) not in live
    finally:
        gate.gate.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_invalid_judge_file_stays_out_of_the_decision(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "data")
    skill = _skill(tmp_path, "writer", "writer", "BLIND_SKILL")
    plan = Experiment(
        purpose="audit",
        skill=skill,
        suite=_blind_suite(skill),
        suite_source="generated",
        task_evidence=classify_tasks(skill, _blind_suite(skill)),
        agent="codex",
        agent_version="0.114.0",
        models=["gpt-5.4"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    # classify_tasks above built a second suite object; use the plan's suite only.
    plan = plan.model_copy(update={"task_evidence": classify_tasks(skill, plan.suite)})
    with store.record(plan) as save:
        asyncio.run(execute(_MatrixAgent(), plan, save))

    (store.root / plan.id / "judge.json").write_text("{", encoding="utf-8")
    snap = build_snapshot(store, include_environment=False)
    run = next(item for item in snap["runs"] if item["id"] == plan.id)  # type: ignore[index]
    assert run["judge"]["status"] == "invalid"
    assert run["has_saved_judge"] is False
    assert run["model_results"]["gpt-5.4"]["action"] == "review"
    judge_path = store.root / plan.id / "judge.json"
    judge_path.unlink()

    def evaluate(model, payload, *, timeout, **_kwargs):  # noqa: ANN001
        return "grader-2026", {
            side: [
                {
                    "index": index,
                    "verdict": "pass" if "BLIND_ENABLED_WIN" in payload[side] else "fail",
                    "reason": "cites the saved answer",
                    "evidence": payload[side],
                }
                for index in range(1, len(payload["criteria"]) + 1)
            ]
            for side in ("A", "B")
        }

    monkeypatch.setattr("skillabl8.judge_provider.evaluate", evaluate)
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    summary = store.judge(plan.id).run(
        "grader",
        run=True,
        output=judge_path,
        resume=None,
        max_calls=100,
        timeout=30,
    )
    assert summary.status == "complete"
    graded = build_snapshot(store, include_environment=False)
    cell = graded["matrix"]["writer"]["gpt-5.4"]  # type: ignore[index]
    assert cell["has_saved_judge"] is True
    assert cell["judge"]["scored_pairs"] == 7
    assert "BLIND_ENABLED_WIN" not in json.dumps(cell["judge"])
    page = export_workbench_html(store, tmp_path / "judged.html").read_text(encoding="utf-8")
    assert "BLIND_ENABLED_WIN" not in page
    assert "Write clear summary" not in page
    assert "cites the saved answer" not in page


def _auth_request(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method)
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def test_config_persistence_and_validation(tmp_path: Path) -> None:
    from skillabl8.config import WorkbenchConfig, config_path, load_config, save_config

    store = Store(tmp_path / "data")
    initial = load_config(store.root)
    assert initial.default_retries == 2
    assert initial.language == "zh"

    cfg = WorkbenchConfig(
        default_agent="api",
        default_models=["gpt-5.4", "anthropic:claude-sonnet-4-5"],
        default_judge_model="gemini:gemini-2.5-pro",
        default_generator_model="gpt-5.4",
        default_provider="openai-compat",
        default_base_url="https://api.example.com/v1/",
        default_retries=3,
        default_runs=2,
        language="en",
    )
    saved = save_config(store.root, cfg)
    assert saved == config_path(store.root)
    assert (saved.stat().st_mode & 0o777) == 0o600
    reloaded = load_config(store.root)
    assert reloaded == cfg
    assert reloaded.default_base_url == "https://api.example.com/v1"

    with pytest.raises(ValueError):
        WorkbenchConfig.model_validate({"api_key": "secret-should-be-rejected"})
    with pytest.raises(ValueError):
        WorkbenchConfig(default_base_url="http://remote.example.com/v1")


def test_lan_safe_mode_enforces_read_only_until_operator_token(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    skill = _skill(root, "csv-helper", "csv-helper", "Keep fields.")
    store = Store(tmp_path / "data")
    server = create_workbench_server(
        store,
        host="127.0.0.1",
        port=0,
        lan=True,
        operator_token="tok-secret-123",
        skill_roots=[root],
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Public routes work without token and omit environment & local paths
        with urllib.request.urlopen(f"{base}/") as resp:
            html = resp.read().decode("utf-8")
            assert "SKILLABL8_WORKBENCH_DATA" not in html
            assert str(skill.path) not in html
        status, auth = _auth_request(f"{base}/api/auth/status")
        assert status == 200
        assert auth == {"lan": True, "authorized": False}

        status, snap = _auth_request(f"{base}/api/snapshot")
        assert status == 200
        assert "environment" not in snap

        with urllib.request.urlopen(f"{base}/api/export.html") as resp:
            assert resp.status == 200
            assert "attachment" in resp.headers.get("Content-Disposition", "")

        # Operator endpoints reject unauthenticated LAN visitors with 401
        for ep in ("/api/skills", "/api/config", "/api/runs/active", "/api/judge/active"):
            st, _ = _auth_request(f"{base}{ep}")
            assert st == 401, ep
        st, _ = _auth_request(
            f"{base}/api/runs/preview", method="POST", payload={"skill": str(skill.path)}
        )
        assert st == 401

        # Wrong token rejected; valid token unlocks operator routes
        st, _ = _auth_request(f"{base}/api/auth/verify", method="POST", payload={"token": "wrong"})
        assert st == 401
        st, verified = _auth_request(
            f"{base}/api/auth/verify", method="POST", payload={"token": "tok-secret-123"}
        )
        assert st == 200
        assert verified["authorized"] is True
        assert "environment" in verified["snapshot"]

        st, listed = _auth_request(f"{base}/api/skills", token="tok-secret-123")
        assert st == 200
        assert listed["skills"][0]["name"] == "csv-helper"

        st, saved_cfg = _auth_request(
            f"{base}/api/config",
            method="PUT",
            payload={"default_models": ["gpt-5.4"], "default_retries": 3, "language": "en"},
            token="tok-secret-123",
        )
        assert st == 200
        assert saved_cfg["default_models"] == ["gpt-5.4"]
        assert saved_cfg["default_retries"] == 3
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_check_studio_author_universal_preview_and_cancel(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    sdir = root / "design-kit"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\nname: design-kit\ndescription: Build responsive landing page hero sections and cards.\n---\n"
        "# Design Kit\nUse clear typographic scale and high contrast.\n",
        encoding="utf-8",
    )
    (sdir / "evals").mkdir()
    (sdir / "evals" / "evals.json").write_text(
        json.dumps(
            {
                "skill_name": "design-kit",
                "evals": [
                    {
                        "id": "case-1",
                        "prompt": "Design a pricing card for a developer tool.",
                        "expected_output": "Clean single-file HTML card with clear CTA.",
                    },
                    {
                        "id": "case-2",
                        "prompt": "Design a hero banner with two actions.",
                        "expected_output": "Balanced hierarchy at desktop and mobile widths.",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    skill = resolve_skill(str(sdir), [root])
    store = Store(tmp_path / "data")
    gate = _GateAgent()
    server = create_workbench_server(
        store,
        host="127.0.0.1",
        port=0,
        skill_roots=[root],
        agent_factory=lambda _kind: gate,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. Skill listing exposes author_evals_count
        st, listed = _auth_request(f"{base}/api/skills")
        assert st == 200
        assert listed["skills"][0]["author_evals_count"] == 2

        # 2. Universal Stage 1 free preview builds stripped CapabilityBrief
        st, u_prev = _auth_request(
            f"{base}/api/runs/preview",
            method="POST",
            payload={
                "skill": str(skill.path),
                "source": "universal",
                "models": ["gpt-5.4"],
                "generator_model": "gpt-5.4",
                "universal_cases": 6,
                "runs": 1,
            },
        )
        assert st == 200, u_prev
        assert u_prev["ready"] is True
        assert u_prev["synthesis_calls"] == 1
        assert u_prev["trials"] == 12
        assert u_prev["brief"]["track"] == "visual"
        assert u_prev["brief"]["modality"] == "visual"

        # 3. Author evals preview + start + graceful cancel
        st, a_prev = _auth_request(
            f"{base}/api/runs/preview",
            method="POST",
            payload={
                "skill": str(skill.path),
                "source": "author",
                "models": ["gpt-5.4"],
                "runs": 1,
            },
        )
        assert st == 200, a_prev
        assert a_prev["ready"] is True
        assert a_prev["tasks"] == 2
        assert a_prev["trials"] == 4
        assert "pricing card" not in json.dumps(a_prev)

        st, started = _auth_request(
            f"{base}/api/runs",
            method="POST",
            payload={
                "skill": str(skill.path),
                "source": "author",
                "models": ["gpt-5.4"],
                "runs": 1,
                "agent": "codex",
                "confirm": True,
                "trials": a_prev["trials"],
            },
        )
        assert st == 200, started
        assert gate.entered.wait(8)

        # Request cancellation while paused on the first trial
        st, cancelling = _auth_request(f"{base}/api/runs/cancel", method="POST", payload={})
        assert st == 200
        assert cancelling["cancelling"] is True
        gate.gate.set()

        deadline = time.time() + 8
        final = cancelling
        while time.time() < deadline:
            _, final = _auth_request(f"{base}/api/runs/active")
            if final["state"] in ("cancelled", "complete", "failed"):
                break
            time.sleep(0.05)
        assert final["state"] == "cancelled"
        assert final["completed"] < final["total"]
    finally:
        gate.gate.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_workbench_judge_preview_and_run(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "data")
    skill = _skill(tmp_path, "writer", "writer", "BLIND_SKILL")
    suite = _blind_suite(skill)
    plan = Experiment(
        purpose="audit",
        skill=skill,
        suite=suite,
        suite_source="generated",
        task_evidence=classify_tasks(skill, suite),
        agent="codex",
        agent_version="0.114.0",
        models=["gpt-5.4"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    with store.record(plan) as save:
        asyncio.run(execute(_MatrixAgent(), plan, save))

    def evaluate(model, payload, *, timeout, **_kwargs):  # noqa: ANN001
        return "grader-2026", {
            side: [
                {
                    "index": index,
                    "verdict": "pass" if "BLIND_ENABLED_WIN" in payload[side] else "fail",
                    "reason": "matches answer",
                    "evidence": payload[side],
                }
                for index in range(1, len(payload["criteria"]) + 1)
            ]
            for side in ("A", "B")
        }

    monkeypatch.setattr("skillabl8.judge_provider.evaluate", evaluate)
    monkeypatch.setenv("CODEX_API_KEY", "fixture")

    server = create_workbench_server(store, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        st, preview = _auth_request(
            f"{base}/api/judge/preview",
            method="POST",
            payload={"run_id": plan.id, "model": "grader"},
        )
        assert st == 200, preview
        assert preview["pairs"] == 7
        assert preview["calls_needed"] == 14
        assert preview["ready"] is True

        st, denied = _auth_request(
            f"{base}/api/judge/start",
            method="POST",
            payload={"run_id": plan.id, "model": "grader", "confirm": False, "calls_needed": 14},
        )
        assert st == 400

        st, started = _auth_request(
            f"{base}/api/judge/start",
            method="POST",
            payload={"run_id": plan.id, "model": "grader", "confirm": True, "calls_needed": 14},
        )
        assert st == 200, started

        deadline = time.time() + 8
        final = started
        while time.time() < deadline:
            _, final = _auth_request(f"{base}/api/judge/active")
            if final["state"] in ("complete", "failed"):
                break
            time.sleep(0.05)
        assert final["state"] == "complete", final
        assert (store.root / plan.id / "judge.json").is_file()

        _, snap = _auth_request(f"{base}/api/snapshot")
        assert snap["matrix"]["writer"]["gpt-5.4"]["has_saved_judge"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_case_and_suite_evidence_api_and_lan_privacy_guard(tmp_path: Path) -> None:
    from skillabl8.demo import populate_workbench_demo

    store = Store(tmp_path / "data")
    demo_runs = populate_workbench_demo(store)
    demo_run_id = str(demo_runs[0]["run_id"])

    # Also store a private non-demo run to confirm LAN read-only blocks its transcript.
    priv_skill = _skill(tmp_path, "priv", "priv-skill", "PRIVATE_RULE")
    priv_plan = Experiment(
        purpose="audit",
        skill=priv_skill,
        suite=_obj_suite(6),
        suite_source="manual",
        agent="codex",
        agent_version="0.114.0",
        models=["model-old"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    with store.record(priv_plan) as save:
        asyncio.run(execute(_MatrixAgent(), priv_plan, save))

    server = create_workbench_server(
        store, host="127.0.0.1", port=0, lan=True, operator_token="sec-tok-123"
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. Public demo showcase case & suite are inspectable even in LAN read-only mode.
        st, suite_data = _auth_request(f"{base}/api/suite?run_id={demo_run_id}")
        assert st == 200, suite_data
        assert suite_data["suite_targets"] == 6
        assert suite_data["suite_controls"] == 1
        assert len(suite_data["tasks"]) == 7

        st, case_data = _auth_request(
            f"{base}/api/case?run_id={demo_run_id}&model=atlas-mini&task_id=react-best-practices-t-1"
        )
        assert st == 200, case_data
        assert case_data["kind"] == "target"
        assert "Promise.all" in case_data["pairs"][0]["enabled"]["answer"]
        assert case_data["pairs"][0]["enabled"]["passed"] is True

        # 2. Private non-demo run is blocked with 403 until operator unlocks.
        st, blocked = _auth_request(
            f"{base}/api/case?run_id={priv_plan.id}&model=model-old&task_id=t1"
        )
        assert st == 403, blocked
        assert blocked["locked"] is True

        st, blocked_suite = _auth_request(f"{base}/api/suite?run_id={priv_plan.id}")
        assert st == 403, blocked_suite

        # 3. Unlocked operator can inspect private run case & suite cleanly.
        st, allowed = _auth_request(
            f"{base}/api/case?run_id={priv_plan.id}&model=model-old&task_id=t1",
            token="sec-tok-123",
        )
        assert st == 200, allowed
        assert allowed["prompt"] == "PRIVATE_PROMPT_TOKEN_1"
        assert allowed["pairs"][0]["baseline"]["passed"] is False
        assert allowed["pairs"][0]["enabled"]["passed"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
