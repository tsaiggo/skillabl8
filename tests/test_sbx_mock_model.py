"""Local HTTP contract for the standalone sandbox fixture. No harness is launched."""

import json
import shlex
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "tools/sbx_poc/mock_model.py"
CONTENTS = (ROOT / "src/skillabl8/example/ticket-code/SKILL.md").read_text(encoding="utf-8")
MANIFEST = "/guest/work tree/.agents/skills/target/SKILL.md"
CHAT = "/v1/chat/completions"
RESPONSES = "/v1/responses"


@pytest.fixture
def service():
    command = [sys.executable, "-I", str(MOCK), "--port", "0", "--manifest", MANIFEST]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={}) as proc:
        try:
            assert proc.stdout is not None
            ready = json.loads(proc.stdout.readline())
            assert ready["host"] == "127.0.0.1" and ready["arm"] == "auto"
            yield ready["port"]
        finally:
            proc.terminate()
            stdout, stderr = proc.communicate(timeout=5)
            assert not stdout and not stderr


def request(port: int, path: str, payload: dict | None = None) -> list[dict]:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        if payload is None:
            connection.request("GET", path)
        else:
            connection.request("POST", path, json.dumps(payload).encode())
        result = connection.getresponse()
        assert result.status == 200
        if result.headers.get_content_type() == "application/json":
            return [json.loads(result.read())]
        assert result.headers.get_content_type() == "text/event-stream"
        chunks = result.read().decode().strip().split("\n\n")
        if path == CHAT:
            assert chunks.pop() == "data: [DONE]"
        return [json.loads(chunk.removeprefix("data: ")) for chunk in chunks]
    finally:
        connection.close()


def test_codex_requests_one_exact_quoted_path_and_never_reads_it(service: int):
    assert request(service, "/health") == [{"status": "ok"}]
    row = {"role": "user", "content": "<skills_instructions>- ticket-code: (file: r0/SKILL.md)"}
    body = {"input": [row], "tools": [{"type": "function", "name": "exec_command"}]}
    call, done = request(service, RESPONSES, body)
    assert done["type"] == "response.completed"
    item = call["item"]
    assert item["name"] == "exec_command"
    assert shlex.split(json.loads(item["arguments"])["cmd"]) == ["cat", MANIFEST]
    result = {"type": "function_call_output", "call_id": item["call_id"], "output": CONTENTS}
    answer, _ = request(service, RESPONSES, {"input": [row, item, result]})
    assert answer["item"]["content"][0]["text"] == "FIN-4"
    result["output"] = "Duplicate payment → FIN-4"
    failed, _ = request(service, RESPONSES, {"input": [row, item, result]})
    assert failed["item"]["content"][0]["text"] == "STUB-READ-FAILED"
    assert request(service, "/stats") == [
        {"responses": 3, "exec_command": 1, "matched": 1, "unmatched": 1}
    ]


def test_opencode_native_skill_stream_and_final_answer(service: int):
    tool = {"name": "skill", "description": "Available skills: ticket-code"}
    body = {"messages": [], "tools": [{"type": "function", "function": tool}], "stream": True}
    first, last = request(service, CHAT, body)
    assert last["choices"][0]["finish_reason"] == "tool_calls"
    call = first["choices"][0]["delta"]["tool_calls"][0]
    assert call["function"]["name"] == "skill"
    assert json.loads(call["function"]["arguments"]) == {"name": "ticket-code"}
    output = {"role": "tool", "tool_call_id": call["id"], "content": CONTENTS}
    first, last = request(service, CHAT, {**body, "messages": [output]})
    assert first["choices"][0]["delta"]["content"] == "FIN-4"
    assert last["choices"][0]["finish_reason"] == "stop"


def test_opencode_v2_uses_skill_directory_id(service: int):
    tool = {
        "name": "skill",
        "description": "Available skills: ticket-code",
        "parameters": {"properties": {"id": {"type": "string"}}},
    }
    body = {"messages": [], "tools": [{"type": "function", "function": tool}], "stream": True}
    first, _ = request(service, CHAT, body)
    call = first["choices"][0]["delta"]["tool_calls"][0]
    assert json.loads(call["function"]["arguments"]) == {"id": "ticket-code"}


def test_plain_prompts_and_unrelated_tools_cannot_supply_the_answer(service: int):
    prompt = {"role": "user", "content": "ticket-code " + CONTENTS}
    unrelated = {"role": "tool", "tool_call_id": "different", "content": CONTENTS}
    sibling = {"role": "system", "content": "Available skill: ticket-code-backup"}
    chat = request(service, CHAT, {"messages": [sibling, prompt, unrelated], "stream": False})
    assert chat[0]["choices"][0]["message"]["content"] == "STUB-NO-SKILL"
    response = request(service, RESPONSES, {"input": [prompt], "stream": False})
    assert response[0]["output"][0]["content"][0]["text"] == "STUB-NO-SKILL"
    assert request(service, "/stats") == [{"responses": 1, "chat": 1, "no_skill": 2}]
