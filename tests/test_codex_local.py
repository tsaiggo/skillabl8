"""macOS smoke tests: SKILLABL8_TEST_CODEX=1 uv run pytest tests/test_codex_local.py."""

import json
import os
import shlex
import shutil
import tempfile
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
from typer.testing import CliRunner

from skillabl8 import codex
from skillabl8.demo import EXAMPLE
from skillabl8.store import Store

pytestmark = pytest.mark.skipif(
    os.getenv("SKILLABL8_TEST_CODEX") != "1", reason="opt-in Codex smoke test"
)


def run_stub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    name: str | tuple[str, ...],
    command: str | None,
    *,
    reply: Callable[[str, str, bool], str] | None = None,
    expected_error: str | None = None,
    max_output_tokens: int | None = None,
) -> tuple[dict, list[str]]:
    from skillabl8.cli import app

    binary = shutil.which("codex")
    if not binary or not Path("/usr/bin/sandbox-exec").exists():
        pytest.skip("Requires Codex CLI and the macOS network sandbox")

    requests: list[str] = []

    class Responses(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            messages = json.dumps(body["input"])
            requests.append(messages)
            # Codex can omit descriptions, but includes names in its skill catalog.
            names = (name,) if isinstance(name, str) else name
            enabled = any(value in messages for value in names)
            if (
                command
                and enabled
                and not any(row["type"] == "function_call_output" for row in body["input"])
            ):
                # Only use the fixed synthetic workspace. Never execute model-supplied code.
                (manifest,) = tmp_path.glob("skillabl8-*/work/.agents/skills/target/SKILL.md")
                cmd = f"{command} {shlex.quote(str(manifest))}"
                tool_args: dict[str, str | int] = {"cmd": cmd}
                if max_output_tokens is not None:
                    tool_args["max_output_tokens"] = max_output_tokens
                item = {
                    "id": "fc_1",
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps(tool_args),
                    "status": "completed",
                    "call_id": "call_1",
                }
            else:
                if reply is not None:
                    answer = reply(body["model"], messages, enabled)
                else:
                    answer = "stub-present" if enabled else "stub-absent"
                item = {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": answer, "annotations": []}],
                }
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in (
                {"type": "response.output_item.done", "output_index": 0, "item": item},
                {"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}},
            ):
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())

        def log_message(self, format: str, *args: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Responses) as server:
        port = server.server_port
        # A provider override alone wouldn't prevent upstream traffic if config regressed.
        profile = (
            "(version 1) (allow default) (deny network-outbound) "
            f'(allow network-outbound (remote ip "localhost:{port}"))'
        )
        arguments = '"$@"'
        if command:
            # macOS rejects nested sandbox-exec. For the fixed tool calls only, the
            # outer sandbox enforces both network and write isolation instead.
            root = json.dumps(str(tmp_path.resolve()), ensure_ascii=False)
            profile += (
                f" (deny file-write*) (allow file-write* (subpath {root}) "
                '(literal "/dev/null") (literal "/dev/ptmx") '
                '(regex #"^/dev/pty.*") (regex #"^/dev/ttys.*"))'
            )
            arguments = '"${@/read-only/danger-full-access}"'
        wrapper = tmp_path / "codex"
        wrapper.write_text(
            "#!/bin/bash\nexport NO_PROXY=localhost,127.0.0.1\n"
            f"exec /usr/bin/sandbox-exec -p {shlex.quote(profile)} "
            f"{shlex.quote(binary)} {arguments}\n"
        )
        wrapper.chmod(0o700)
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path.resolve()))
        monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("CODEX_HOME", str(tmp_path))
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setenv("CODEX_API_KEY", "local-only")
        config = f"""model_provider = "stub"
{codex.CONFIG}
[model_providers.stub]
name = "Local Responses stub"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
env_key = "CODEX_API_KEY"
request_max_retries = 0
stream_max_retries = 0
"""
        monkeypatch.setattr(codex, "CONFIG", config)
        if not {"--from", "--model", "-m"}.intersection(args):
            args.extend(["--model", "gpt-5.4"])
        args.extend(["--data-dir", str(tmp_path / "results"), "--json"])
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            result = CliRunner().invoke(app, args)
        finally:
            server.shutdown()
            worker.join()

    if expected_error:
        assert result.exit_code == 2 and expected_error in result.stderr, result.output
        assert not requests
        return {}, requests
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout), requests


@pytest.mark.parametrize(
    ("command", "read"), [(None, "not_observed"), ("echo cat", "unknown"), ("cat", "verified")]
)
def test_real_codex_inventory_and_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str | None, read: str
):
    name = "abl8-local-canary"
    prompt = "Send a short greeting."
    skill = tmp_path / name
    skill.mkdir()
    (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Greet people\n---\nHello!\n")
    task = {"id": "check", "prompt": prompt, "expect": {"answer": "stub-present"}}
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({"version": 1, "tasks": [task]}))
    args = ["eval", str(skill), "--suite", str(suite)]
    report, requests = run_stub(tmp_path, monkeypatch, args, name, command)
    assert sorted(name in request for request in requests) == [False, True] + [True] * bool(command)
    assert all(prompt in request and "stub-present" not in request for request in requests)
    if command:
        output = next(row for row in requests if '"type": "function_call_output"' in row)
        assert ("Greet people" in json.loads(output)[-1]["output"]) == (command == "cat")
    log = tmp_path / "results" / report["id"] / "trials.jsonl"
    trials = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(trials) == 2
    assert {t["arm"]: (t["answer"], t["passed"], t["error"]) for t in trials} == {
        "baseline": ("stub-absent", False, None),
        "enabled": ("stub-present", True, None),
    }
    assert {t["arm"]: t["skill_read"] for t in trials} == {"baseline": "unknown", "enabled": read}
    assert "Greet people" not in log.read_text() and "SKILL.md" not in log.read_text()


def test_real_codex_audit_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    args = ["audit", str(EXAMPLE), "--run"]
    audit, requests = run_stub(tmp_path, monkeypatch, args, "ticket-code", "cat")
    run_id = audit["skills"][0]["run_id"]
    store = Store(tmp_path / "results")
    assert [row.id for row in store.history(10)] == [run_id]
    report = store.report(run_id)
    assert report.status == "complete" and report.expected == report.recorded == 8
    assessment = report.assessments["gpt-5.4"]
    assert audit["skills"][0]["assessments"]["gpt-5.4"] == assessment.model_dump(mode="json")
    assert assessment.recommendation == "insufficient_evidence"
    assert assessment.reads.verified == 4
    assert len(assessment.targets.per_task) == 3
    assert assessment.controls and len(assessment.controls.per_task) == 1
    assert sum("ticket-code" not in row for row in requests) == 4
    outputs = [json.loads(row)[-1].get("output", "") for row in requests]
    assert sum("Duplicate payment → FIN-4" in output for output in outputs) == 4
    trials = [json.loads(line) for line in report.evidence.read_text().splitlines()]
    assert len({t["task_id"] for t in trials}) == 4
    for trial in trials:
        assert trial["passed"] is False and trial["error"] is None
        enabled = trial["arm"] == "enabled"
        assert trial["visible"] is enabled
        assert trial["skill_read"] == ("verified" if enabled else "unknown")
        assert trial["skill_read_evidence"] == ("codex_cat" if enabled else None)


@pytest.mark.parametrize(
    ("implicit", "size", "max_output_tokens", "truncated"),
    [
        (False, 84_104, None, True),
        (True, 4096, None, False),
        (True, 4097, None, False),
        (True, 4097, 50, True),
        (True, 84_104, None, True),
    ],
)
def test_codex_policy_and_large_process_reads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    implicit: bool,
    size: int,
    max_output_tokens: int | None,
    truncated: bool,
):
    name = "abl8-policy-canary"
    skill = tmp_path / name
    (skill / "agents").mkdir(parents=True)
    (skill / "agents/openai.yaml").write_text(
        f"policy:\n  allow_implicit_invocation: {str(implicit).lower()}\n"
    )
    header = f"---\nname: {name}\ndescription: Greet people\n---\n"
    marker = "SENTINEL_MIDDLE\n"
    padding = size - len(header + marker)
    left = padding // 2
    manifest = header + ("alpha " * size)[:left] + marker + ("bravo " * size)[: padding - left]
    assert len(manifest.encode()) == size
    (skill / "SKILL.md").write_text(manifest)
    task = {"id": "check", "prompt": "Greet me.", "expect": {"answer": "stub-present"}}
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({"version": 1, "tasks": [task]}))
    args = ["eval", str(skill), "--suite", str(suite)]
    report, requests = run_stub(
        tmp_path,
        monkeypatch,
        args,
        name,
        "cat",
        expected_error=None if implicit else "allow_implicit_invocation",
        max_output_tokens=max_output_tokens,
    )
    if not implicit:
        assert not requests and not (tmp_path / "results").exists()
        return
    assert sorted(name in request for request in requests) == [False, True, True]
    (output,) = [
        item["output"]
        for request in requests
        for item in json.loads(request)
        if item["type"] == "function_call_output"
    ]
    # Codex can shorten the next model request after emitting a complete process read.
    assert ("truncated" in output) is truncated
    assert (marker in output) is not truncated
    assert (manifest in output) is not truncated
    store = Store(tmp_path / "results")
    saved = store.report(report["id"])
    assert saved.assessments["gpt-5.4"].reads.verified == 1
    assert saved.assessments["gpt-5.4"].reads.unknown == 0
    assert saved.assessments["gpt-5.4"].model_delivery == "unknown"
    assert "SENTINEL_MIDDLE" not in saved.evidence.read_text()


def test_real_batch_never_lists_or_reads_a_sibling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    names = ("abl8-batch-pear", "abl8-batch-plum")
    root = tmp_path / "installed"
    for name in names:
        path = root / name
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Map the given label to a team.\n---\n"
            f"Input: order\nOutput: {name}-result\n"
        )
    batch, requests = run_stub(tmp_path, monkeypatch, ["audit", str(root), "--run"], names, "cat")
    assert len({item["run_id"] for item in batch["skills"]}) == 2
    assert batch["planned_trials"] == 8
    # Each pair sends one baseline request and two enabled requests (before and after cat).
    assert len(requests) == 12
    assert sum(all(name not in row for name in names) for row in requests) == 4
    for name in names:
        assert sum(name in row for row in requests) == 4
        assert sum(f"{name}-result" in row for row in requests) == 2
    for item in batch["skills"]:
        assert item["assessments"]["gpt-5.4"]["reads"]["verified"] == 2


@pytest.mark.parametrize("purpose", ["try", "upgrade"])
def test_real_codex_skill_decisions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, purpose: str):
    # One target and a control. The old model gains one pass with the skill,
    # but the new model succeeds either way. One example cannot establish value.
    name = "abl8-lifecycle-canary"
    skill = tmp_path / name
    skill.mkdir()
    manifest = f"---\nname: {name}\ndescription: Map labels.\n---\nInput: orders\nOutput: ORD-7\n"
    (skill / "SKILL.md").write_text(manifest)
    old, new = "gpt-5.3-codex", "gpt-5.4"
    models = [old] if purpose == "try" else [old, new]
    args = (
        ["try", str(skill), "-m", old]
        if purpose == "try"
        else ["audit", str(skill), "--from", old, "--to", new]
    )

    def reply(model: str, messages: str, enabled: bool) -> str:
        if "REF-582" in messages:
            return "REF-582"
        return "ORD-7" if enabled or model == new else "other"

    result, requests = run_stub(tmp_path, monkeypatch, [*args, "--run"], name, "cat", reply=reply)
    assert result["purpose"] == purpose and result["models"] == models
    (finding,) = result["skills"]
    saved = Store(tmp_path / "results").report(finding["run_id"]).model_dump(mode="json")
    assert saved["purpose"] == purpose
    assert saved["decisions"] == finding["decisions"]
    assert saved["upgrade"] == finding["upgrade"]
    assert saved["expected"] == saved["recorded"] == 4 * len(models)
    assert sum(name not in request for request in requests) == 2 * len(models)
    assert sum("Output: ORD-7" in request for request in requests) == 2 * len(models)
    for model in models:
        assessment = finding["assessments"][model]
        decision = finding["decisions"][model]
        assert assessment["target_reads"]["verified"] == 1
        assert assessment["targets"]["delta"] == (1 if model == old else 0)
        # The one example comes from SKILL.md. It measures replay only.
        assert decision["verified_reads"] == decision["target_pairs"] == 0
        assert decision["target_delta"] is None
        assert assessment["recommendation"] == "insufficient_evidence"
        assert decision["action"] == "review"
    if purpose == "upgrade":
        upgrade = finding["upgrade"]
        assert (upgrade["from_model"], upgrade["to_model"]) == (old, new)
        assert upgrade["change"] is None
        assert upgrade["action"] == "review"
    else:
        assert finding["upgrade"] is None
    assert (skill / "SKILL.md").read_text() == manifest
    assert not list(tmp_path.glob("skillabl8-*"))


def test_shared_writing_benchmark_keeps_rubrics_out_of_both_arms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from skillabl8.benchmarks import compose

    name = "abl8-editor-canary"
    skill = tmp_path / name
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Rewrite prose for clarity.\n---\nKeep it brief.\n"
    )
    suite = compose(["writing"])
    assert suite.benchmark
    audit, requests = run_stub(
        tmp_path, monkeypatch, ["audit", str(skill), "--benchmark", "auto", "--run"], name, "cat"
    )
    item = audit["skills"][0]
    assert item["benchmark"]["checksum"] == suite.benchmark.checksum
    assert len(requests) == 24 and sum(name not in r for r in requests) == 8
    for rubric in suite.benchmark.rubrics.values():
        for criterion in rubric.criteria:
            assert all(json.dumps(criterion)[1:-1] not in r for r in requests)
    report = Store(tmp_path / "results").report(item["run_id"])
    scores = report.benchmark_results["gpt-5.4"]["writing"]
    assert scores.targets.pending_pairs == scores.target_reads.verified == 6
    assert scores.controls.pending_pairs == scores.control_reads.verified == 2
    assert report.decisions["gpt-5.4"].action == "review"


def test_shared_frontend_benchmark_renders_real_screenshots_and_isolates_rubrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from skillabl8 import judge_provider, visual
    from skillabl8.author_review import visual_review_path
    from skillabl8.benchmarks import compose

    try:
        visual.find_browser()
    except ValueError:
        pytest.skip("Requires a local Chromium-family browser")

    name = "abl8-frontend-canary"
    skill = tmp_path / name
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Design responsive landing pages and web interfaces.\n---\n"
        "Use clear typography and avoid horizontal overflow.\n"
    )
    suite = compose(["frontend"])
    assert suite.benchmark

    good_html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<style>*{box-sizing:border-box}body{margin:0;padding:24px;font-family:system-ui;"
        "background:#faf7f0;color:#14213d}main{max-width:960px;margin:0 auto}</style></head>"
        "<body><main><h1>Workshop &amp; Notice</h1><p>Proof pickup</p><p>Room 6</p>"
        "<p>Thursday at 3 pm</p><button>Reserve a seat</button></main></body></html>"
    )
    bad_html = (
        "<!doctype html><html><head><style>body{margin:0}.box{width:920px;height:60px}</style>"
        "</head><body><div class='box'>Wide fixed layout</div>"
        "<img src='https://example.invalid/blocked.png'>"
        "<script>document.body.innerHTML='PWNED';</script></body></html>"
    )

    audit, requests = run_stub(
        tmp_path,
        monkeypatch,
        ["audit", str(skill), "--benchmark", "auto", "--run"],
        name,
        "cat",
        reply=lambda _m, _msg, enabled: good_html if enabled else bad_html,
    )
    item = audit["skills"][0]
    rid = item["run_id"]
    assert item["benchmark"]["packs"] == ["frontend"]
    assert item["benchmark"]["visual"] == 4
    assert len(requests) == 12 and sum(name not in r for r in requests) == 4
    for rubric in suite.benchmark.rubrics.values():
        for criterion in rubric.criteria:
            assert all(json.dumps(criterion)[1:-1] not in r for r in requests)

    store = Store(tmp_path / "results")
    sheet = tmp_path / "blind.json"
    store.report(rid, review_out=sheet)
    gallery = visual_review_path(sheet)
    assert sheet.is_file() and gallery.is_file()
    assert "data:image/png;base64," in gallery.read_text()

    # Exercise real headless Chrome rendering inside visual judge with a stubbed judge API.
    monkeypatch.setenv("CODEX_API_KEY", "local-only")

    def fake_visual_judge(model, payload, *, timeout):
        assert len(payload["A"]["images"]) == len(payload["B"]["images"]) == 2
        res = {}
        for side in ("A", "B"):
            ok = all(
                vp["horizontal_overflow_px"] == 0 and vp["blocked_requests"] == 0
                for vp in payload[side]["viewports"]
            )
            res[side] = [
                {
                    "index": i,
                    "verdict": "pass" if ok else "fail",
                    "reason": "Checked rendered screenshots and layout diagnostics.",
                    "evidence": "390px and 1440px screenshots verified."
                    if ok
                    else "390px overflow and blocked external request.",
                }
                for i in range(1, len(payload["criteria"]) + 1)
            ]
        return "vision-stub-2026", res

    monkeypatch.setattr(judge_provider, "evaluate_visual", fake_visual_judge)
    judged = tmp_path / "visual-judge.json"
    summary = store.judge(rid).run(
        "vision-stub", run=True, output=judged, resume=None, max_calls=20, timeout=30
    )
    assert summary.status == "complete" and summary.scored_pairs == 4
    assert summary.visual_pairs == 4 and summary.renderer and "Chrome" in summary.renderer
    final = store.report(rid, judge_in=judged)
    scores = final.benchmark_results["gpt-5.4"]["frontend"]
    assert scores.targets.judged_pairs == 3 and scores.targets.scored.delta == 1
    assert scores.controls.judged_pairs == 1 and scores.controls.scored.delta == 1
    assert final.decisions["gpt-5.4"].action == "review"
