"""macOS smoke test: SKILLABL8_TEST_CODEX=1 uv run pytest tests/test_codex_local.py."""

import json
import os
import shlex
import shutil
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
from typer.testing import CliRunner

from skillabl8 import codex


@pytest.mark.skipif(os.getenv("SKILLABL8_TEST_CODEX") != "1", reason="opt-in Codex smoke test")
def test_real_codex_inventory_and_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from skillabl8.cli import app

    binary = shutil.which("codex")
    if not binary or not Path("/usr/bin/sandbox-exec").exists():
        pytest.skip("Requires Codex CLI and the macOS network sandbox")

    name = "abl8-local-canary"
    prompt = "Send a short greeting."
    skill = tmp_path / name
    skill.mkdir()
    (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Greet people\n---\nHello!\n")
    task = {"id": "check", "prompt": prompt, "expect": {"answer": "stub-present"}}
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({"version": 1, "tasks": [task]}))
    data = tmp_path / "results"
    requests: list[str] = []

    class Responses(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            messages = json.dumps(body["input"])
            requests.append(messages)
            # Codex can omit descriptions, but includes names in its skill catalog.
            answer = "stub-present" if name in messages else "stub-absent"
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
        wrapper = tmp_path / "codex"
        wrapper.write_text(
            "#!/bin/sh\nexport NO_PROXY=localhost,127.0.0.1\n"
            f"exec /usr/bin/sandbox-exec -p {shlex.quote(profile)} "
            f'{shlex.quote(binary)} "$@"\n'
        )
        wrapper.chmod(0o700)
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
        args = ["eval", str(skill), "--suite", str(suite), "--model", "gpt-5.4"]
        args.extend(["--data-dir", str(data), "--json"])
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            result = CliRunner().invoke(app, args)
        finally:
            server.shutdown()
            worker.join()

    assert result.exit_code == 0, (result.output, result.exception)
    assert sorted(name in request for request in requests) == [False, True]
    assert all(prompt in request and "stub-present" not in request for request in requests)
    log = data / json.loads(result.stdout)["id"] / "trials.jsonl"
    trials = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(trials) == 2
    assert {t["arm"]: (t["answer"], t["passed"], t["error"]) for t in trials} == {
        "baseline": ("stub-absent", False, None),
        "enabled": ("stub-present", True, None),
    }
