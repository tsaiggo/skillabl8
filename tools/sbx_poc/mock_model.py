#!/usr/bin/env python3
"""Offline ticket-code fixture for Codex Responses and OpenCode Chat Completions.

Run inside the isolated guest with --manifest /absolute/guest/path/to/SKILL.md.
This process never opens that path. It returns a scripted tool call to the harness.
The reply tests transport only. It is not a model verdict or proof of skill use.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath
from threading import Lock
from uuid import uuid4

SKILL = "ticket-code"
SKILL_NAME = re.compile(rf"(?<![\w.-]){re.escape(SKILL)}(?![\w.-])")
CALL_ID = "call_sbx_ticket_code"
MARKERS = ("Duplicate payment → FIN-4", "Locked account → IAM-7", "Delivery delay → SHP-2")


def advertised(body: dict, rows: list[dict]) -> bool:
    # The catalog can be in Codex's injected user context, OpenCode's system
    # prompt, or the description of the native skill tool. Ignore plain prompts.
    for row in rows:
        text = json.dumps(row.get("content"), ensure_ascii=False)
        if SKILL_NAME.search(text) and (
            row.get("role") in ("developer", "system") or "<skills_instructions>" in text
        ):
            return True
    catalog = json.dumps([body.get("instructions"), body.get("tools")], ensure_ascii=False)
    return SKILL_NAME.search(catalog) is not None


def reply(body: dict, chat: bool, args: argparse.Namespace) -> tuple[str, str, dict | None]:
    rows = body.get("messages" if chat else "input")
    if isinstance(rows, str) and not chat:
        rows = [{"role": "user", "content": rows}]
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError
    if args.arm == "baseline":
        return "no_skill", "STUB-NO-SKILL", None
    for row in reversed(rows):
        if chat and row.get("role") == "tool" and row.get("tool_call_id") == CALL_ID:
            output = row.get("content")
        elif (
            not chat and row.get("type") == "function_call_output" and row.get("call_id") == CALL_ID
        ):
            output = row.get("output")
        else:
            continue
        text = json.dumps(output, ensure_ascii=False)
        if all(marker in text for marker in MARKERS):
            return "matched", "FIN-4", None
        return "unmatched", "STUB-READ-FAILED", None

    if args.arm == "auto" and not advertised(body, rows):
        return "no_skill", "STUB-NO-SKILL", None
    definitions = [tool.get("function", tool) for tool in body.get("tools", [])]
    tools = {tool.get("name"): tool for tool in definitions}
    cmd = f"cat {shlex.quote(args.manifest)}"
    if chat:
        if args.opencode_tool != "read" and "skill" in tools:
            properties = tools["skill"].get("parameters", {}).get("properties", {})
            return "skill", "skill", {"id" if "id" in properties else "name": SKILL}
        if args.opencode_tool != "skill" and "read" in tools:
            return "read", "read", {"filePath": args.manifest}
    elif "exec_command" in tools:
        return "exec_command", "exec_command", {"cmd": cmd}
    elif "shell_command" in tools:
        return "shell_command", "shell_command", {"command": cmd}
    elif "shell" in tools:
        return "shell", "shell", {"command": ["cat", args.manifest]}
    return "unsupported", "STUB-NO-TOOL", None


def responses(value: str, params: dict | None, stream: bool) -> list[dict]:
    if params is not None:
        item = {
            "type": "function_call",
            "name": value,
            "arguments": json.dumps(params),
            "id": "fc_sbx",
            "call_id": CALL_ID,
            "status": "completed",
        }
    else:
        item = {
            "type": "message",
            "id": "msg_sbx",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": value, "annotations": []}],
        }
    response = {"id": "resp_" + uuid4().hex, "object": "response", "status": "completed"}
    if not stream:
        return [{**response, "output": [item]}]
    return [
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": response},
    ]


def completions(value: str, params: dict | None, stream: bool) -> list[dict]:
    info = {"id": "chatcmpl-" + uuid4().hex, "created": int(time.time()), "model": "stub"}
    message: dict = {"role": "assistant"}
    if params is not None:
        call = {
            "id": CALL_ID,
            "type": "function",
            "function": {"name": value, "arguments": json.dumps(params)},
        }
        message["tool_calls"] = [{"index": 0, **call} if stream else call]
        finish = "tool_calls"
    else:
        message["content"] = value
        finish = "stop"
    if not stream:
        choice = {"index": 0, "message": message, "finish_reason": finish}
        return [{**info, "object": "chat.completion", "choices": [choice]}]
    return [
        {
            **info,
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }
        for delta, reason in ((message, None), ({}, finish))
    ]


class Fixture(ThreadingHTTPServer):
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.stats: Counter[str] = Counter()
        self.lock = Lock()
        super().__init__((args.host, args.port), Handler)


class Handler(BaseHTTPRequestHandler):
    @property
    def fixture(self) -> Fixture:
        assert isinstance(self.server, Fixture)
        return self.server

    def log_message(self, format: str, *args: object) -> None:
        pass  # Do not log requests, paths or headers.

    def send_body(self, body: bytes, mime: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def json(self, data: dict, code: int = 200) -> None:
        self.send_body(json.dumps(data).encode(), "application/json", code)

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if path == "/health":
            self.json({"status": "ok"})
        elif path == "/stats":
            with self.fixture.lock:
                stats = dict(self.fixture.stats)
            self.json(stats)
        elif path in ("/models", "/v1/models"):
            self.json({"object": "list", "data": [{"object": "model", "id": "stub"}]})
        else:
            self.json({"error": "unknown route"}, 404)

    def do_POST(self) -> None:
        path = self.path.partition("?")[0].removeprefix("/v1")
        if path not in ("/chat/completions", "/responses"):
            self.json({"error": "unknown route"}, 404)
            return
        chat = path == "/chat/completions"
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4 * 1024 * 1024:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            status, value, params = reply(body, chat, self.fixture.args)
            stream = body.get("stream", not chat)
        except (AttributeError, TypeError, ValueError, RecursionError):
            self.json({"error": "invalid fixture request"}, 400)
            return
        with self.fixture.lock:
            self.fixture.stats["chat" if chat else "responses"] += 1
            self.fixture.stats[status] += 1
        events = (completions if chat else responses)(value, params, stream)
        if not stream:
            self.json(events[0])
            return
        payload = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        if chat:
            payload += "data: [DONE]\n\n"
        self.send_body(payload.encode(), "text/event-stream")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--manifest", required=True, help="Absolute path in the harness workspace")
    parser.add_argument("--arm", choices=["auto", "enabled", "baseline"], default="auto")
    parser.add_argument("--opencode-tool", choices=["auto", "skill", "read"], default="auto")
    args = parser.parse_args()
    path = PurePosixPath(args.manifest)
    if not path.is_absolute() or path.name != "SKILL.md" or ".." in path.parts:
        parser.error("--manifest must be an absolute path ending in /SKILL.md")
    with Fixture(args) as server:
        print(
            json.dumps({"host": args.host, "port": server.server_port, "arm": args.arm}), flush=True
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
