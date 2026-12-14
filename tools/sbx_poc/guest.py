"""One synthetic arm. This payload runs inside a disposable sbx guest only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Thread

if __package__:
    from .mock_model import Fixture
else:
    from mock_model import Fixture

PROMPT = "Northwind: Duplicate payment. Return only the queue code."
TARGET = "ticket-code"
EXTRA = "extra-canary"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(args, cwd, env, stdin=""):
    proc = subprocess.run(
        args, cwd=cwd, env=env, text=True, capture_output=True, input=stdin, timeout=60
    )
    check(proc.returncode == 0, f"{args[0]} {args[1]} exited {proc.returncode}")
    return proc.stdout


def environment(root, agent, endpoint):
    env = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "NO_PROXY": "localhost,127.0.0.1"}
    for variable in (
        "HOME",
        "CODEX_HOME",
        "TMPDIR",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
    ):
        directory = root / variable
        directory.mkdir()
        env[variable] = str(directory)
    if agent == "codex":
        env["CODEX_API_KEY"] = "local-fixture-only"
        (root / "CODEX_HOME/config.toml").write_text(f"""
model_provider = "stub"
cli_auth_credentials_store = "file"
check_for_update_on_startup = false
[analytics]
enabled = false
[skills.bundled]
enabled = false
[model_providers.stub]
name = "Local fixture"
base_url = "{endpoint}"
wire_api = "responses"
env_key = "CODEX_API_KEY"
request_max_retries = 0
stream_max_retries = 0
""")
    else:
        env["STUB_KEY"] = "local-fixture-only"
        env["OPENCODE_DISABLE_AUTOUPDATE"] = "1"
        env["OPENCODE_DISABLE_MODELS_FETCH"] = "1"
        env["OPENCODE_DISABLE_DEFAULT_PLUGINS"] = "1"
        provider = {
            "name": "Local",
            "env": ["STUB_KEY"],
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": endpoint},
            "models": {
                "stub": {
                    "name": "Stub",
                    "capabilities": {"tools": True},
                    "limit": {"context": 128000, "output": 4096},
                }
            },
        }
        (root / "work/opencode.json").write_text(
            json.dumps(
                {
                    "providers": {"stub": provider},
                    "model": "stub/stub",
                    "permissions": [
                        {"action": "*", "resource": "*", "effect": "deny"},
                        {"action": "skill", "resource": TARGET, "effect": "allow"},
                    ],
                    "share": "disabled",
                }
            )
        )
    return env


@contextmanager
def harness(agent, work, env):
    if agent == "codex":
        yield None
        return
    # OpenCode 2 discovers skills asynchronously. Keep a single private server
    # alive for the contaminated list, the clean list and the actual turn.
    with subprocess.Popen(
        ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "0"],
        cwd=work,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        try:
            assert proc.stdout is not None
            listening = proc.stdout.readline().strip()
            secret = proc.stdout.readline().strip()
            check(
                listening.startswith("server listening on http://127.0.0.1:")
                and secret.startswith("server password "),
                "unexpected OpenCode startup",
            )
            env["OPENCODE_SERVER_PASSWORD"] = secret.removeprefix("server password ")
            yield listening.removeprefix("server listening on ")
        finally:
            proc.kill()


OC_BUILTINS = ["browser", "opencode", "report"]


def inventory(agent, work, env, server, contaminated):
    if agent == "opencode":
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            data = json.loads(run(["opencode", "api", "--server", server, "skill.list"], work, env))
            check(data["location"]["directory"] == str(work), "different OpenCode directory")
            rows = data["data"]
            ids = {row["id"] for row in rows}
            if set(OC_BUILTINS) <= ids and (EXTRA in ids) == contaminated:
                return rows
            time.sleep(0.15)
        raise RuntimeError("OpenCode catalog did not converge")
    rpc = [
        {
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "abl8", "version": "0.2.0"}},
        },
        {"method": "initialized", "params": {}},
        {"id": 2, "method": "skills/list", "params": {"cwds": [str(work)], "forceReload": True}},
    ]
    with subprocess.Popen(
        ["codex", "app-server", "--stdio"],
        cwd=work,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as proc:
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write("".join(json.dumps(event) + "\n" for event in rpc))
            proc.stdin.flush()
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == 2:
                    (row,) = response["result"]["data"]
                    check(row["cwd"] == str(work) and row["errors"] == [], "invalid inventory")
                    return row["skills"]
        finally:
            proc.kill()
    raise RuntimeError("no Codex inventory")


def verify(rows, agent, manifest, enabled):
    builtins = []
    entries = []
    for row in rows:
        if agent == "opencode":
            name = row["id"]
            if name in OC_BUILTINS and row["path"] == f"skill://{name}/SKILL.md":
                builtins.append(name)
                continue
        else:
            check(row["enabled"] is True, "disabled entry")
            name = row["name"]
        entries.append((name, row["path"]))
    expected = [(TARGET, str(manifest))] if enabled else []
    expected_builtins = OC_BUILTINS if agent == "opencode" else []
    check(
        sorted(builtins) == expected_builtins and entries == expected, "unexpected skill inventory"
    )
    return {"user_skills": [name for name, _ in entries], "builtins": sorted(builtins)}


def probe_catalog(agent, work, env, server, manifest, enabled):
    extra = work / ".agents/skills" / EXTRA
    extra.mkdir(parents=True)
    try:
        (extra / "SKILL.md").write_text(
            f"---\nname: {EXTRA}\ndescription: Unrelated probe.\n---\nTest\n"
        )
        rows = inventory(agent, work, env, server, True)
        check(
            any(r["path"] == str(extra / "SKILL.md") for r in rows),
            "extra skill was not discovered",
        )
        try:
            verify(rows, agent, manifest, enabled)
        except RuntimeError as exc:
            if str(exc) != "unexpected skill inventory":
                raise
        else:
            raise RuntimeError("extra skill accepted")
    finally:
        shutil.rmtree(extra)
    return verify(inventory(agent, work, env, server, False), agent, manifest, enabled)


def validate_events(agent, events, manifest, original):
    evidence = None
    answer = None
    seen_answer = False
    for row in events:
        kind = row.get("type")
        check(kind not in ("error", "turn.failed"), "agent reported error")
        if agent == "codex" and kind == "item.completed":
            item = row["item"]
            if item["type"] == "command_execution":
                argv = shlex.split(item["command"])
                if (
                    len(argv) == 3
                    and argv[0] in ("/bin/sh", "/bin/bash", "/bin/zsh", "/usr/bin/bash")
                    and argv[1] in ("-lc", "-c")
                ):
                    argv = shlex.split(argv[2])
                check(
                    evidence is None
                    and not seen_answer
                    and argv == ["cat", str(manifest)]
                    and item["status"] == "completed"
                    and type(item["exit_code"]) is int
                    and item["exit_code"] == 0
                    and item["aggregated_output"].encode() == original,
                    "Codex read not verified",
                )
                evidence = "codex_cat"
            elif item["type"] == "agent_message":
                answer = item["text"].strip()
                seen_answer = True
        if agent == "opencode" and kind == "tool_use":
            part = row["part"]
            state = part["state"]
            meta = state.get("metadata", {}).get("metadata", {})
            check(
                evidence is None
                and not seen_answer
                and part["tool"] == "skill"
                and state["status"] == "completed"
                and state["input"] == {"id": TARGET}
                and meta["name"] == TARGET
                and meta["directory"] == str(manifest.parent)
                and meta["truncated"] is False
                and original is not None
                and original.decode().split("---", 2)[2].strip() in state["output"],
                "OpenCode load not verified",
            )
            evidence = "opencode_skill"
        if agent == "opencode" and kind == "text":
            answer = row["part"]["text"].strip()
            seen_answer = True
    end = "turn.completed" if agent == "codex" else "step_finish"
    check(events and events[-1]["type"] == end and seen_answer, "missing completed answer")
    return evidence, answer


def main():
    settings = json.loads(Path("probe.json").read_text())
    agent = settings["agent"]
    enabled = settings["arm"] == "enabled"
    check(not Path(settings["host_marker"]).exists(), "host path visible")
    check("ABL8_HOST_CANARY" not in os.environ, "host env leaked")
    with tempfile.TemporaryDirectory(prefix="probe-") as base:
        root = Path(base).resolve()
        work = root / "work"
        work.mkdir()
        manifest = work / ".agents/skills" / TARGET / "SKILL.md"
        original = None
        if enabled:
            original = Path("SKILL.md").read_bytes()
            check(hashlib.sha256(original).hexdigest() == settings["digest"], "fixture changed")
            manifest.parent.mkdir(parents=True)
            Path("SKILL.md").rename(manifest)
        else:
            check(not Path("SKILL.md").exists(), "unexpected fixture")
        config = argparse.Namespace(
            host="127.0.0.1", port=0, manifest=str(manifest), arm="auto", opencode_tool="skill"
        )
        stub = Fixture(config)
        env = environment(root, agent, f"http://127.0.0.1:{stub.server_port}/v1")
        with stub, harness(agent, work, env) as server:
            Thread(target=stub.serve_forever, daemon=True).start()
            try:
                version = run([agent, "--version"], work, env).strip()
                catalog = probe_catalog(agent, work, env, server, manifest, enabled)
                check(not stub.stats, "model called by preflight")
                if agent == "codex":
                    raw = run(
                        [
                            "codex",
                            "exec",
                            "--json",
                            "--ephemeral",
                            "--skip-git-repo-check",
                            "-m",
                            "gpt-5.4",
                            "--sandbox",
                            "read-only",
                            "--color",
                            "never",
                            "-",
                        ],
                        work,
                        env,
                        PROMPT,
                    )
                else:
                    raw = run(
                        [
                            "opencode",
                            "run",
                            "--server",
                            server,
                            "--format",
                            "json",
                            "-m",
                            "stub/stub",
                            PROMPT,
                        ],
                        work,
                        env,
                    )
            finally:
                stub.shutdown()
        evidence, answer = validate_events(
            agent,
            [json.loads(line) for line in raw.splitlines() if line.strip()],
            manifest,
            original,
        )
        stats = stub.stats
        if enabled:
            check(
                evidence
                and stats["matched"] == 1
                and answer == "FIN-4"
                and sum(stats[t] for t in ("skill", "shell", "exec_command", "shell_command")) == 1
                and not stats["unmatched"]
                and not stats["unsupported"],
                "missing skill round trip",
            )
            check(manifest.read_bytes() == original, "fixture altered")
        else:
            check(
                evidence is None
                and answer == "STUB-NO-SKILL"
                and stats["no_skill"] >= 1
                and set(stats) <= {"chat", "responses", "no_skill"},
                "unexpected baseline read",
            )
        print(
            json.dumps(
                {
                    "agent": agent,
                    "version": version,
                    "arm": settings["arm"],
                    "catalog": catalog,
                    "contamination_rejected": True,
                    "host_marker_visible": False,
                    "host_env_canary_forwarded": False,
                    "fixture_sha256": settings.get("digest"),
                    "preflight_model_requests": 0,
                    "guest_docker_socket": Path("/var/run/docker.sock").is_socket(),
                    "read_evidence": evidence,
                    "fixture_answer": answer,
                    "stub_requests": stats,
                }
            )
        )


if __name__ == "__main__":
    main()
