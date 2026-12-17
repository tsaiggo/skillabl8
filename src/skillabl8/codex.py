"""Run Codex from a fresh profile, checking discovery before every invocation."""

import asyncio
import json
import os
import shutil
import signal
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from importlib.metadata import version
from pathlib import Path

from .agent import Arm, Completion
from .codex_trace import ManifestTrace
from .policy import implicit_issue
from .skills import Skill
from .suite import Task

_MANIFEST = Path(".agents/skills/target/SKILL.md")
CONFIG = """\
cli_auth_credentials_store = "file"
check_for_update_on_startup = false
[analytics]
enabled = false
[skills.bundled]
enabled = false
"""


def isolated_env(base: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT", "PATHEXT") if k in os.environ}
    for key, suffix in {
        "HOME": "home",
        "USERPROFILE": "home",
        "CODEX_HOME": "codex",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "data",
        "XDG_CACHE_HOME": "cache",
        "XDG_STATE_HOME": "state",
        "TMPDIR": "tmp",
        "TMP": "tmp",
        "TEMP": "tmp",
    }.items():
        directory = base / suffix
        directory.mkdir(exist_ok=True)
        env[key] = str(directory)
    return env


@asynccontextmanager
async def _process(
    args: list[str], cwd: Path, env: dict[str, str]
) -> AsyncIterator[asyncio.subprocess.Process]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=os.name == "posix",
        limit=8 * 1024 * 1024,
    )
    try:
        yield proc
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            # Drain outstanding pipe buffers, including on timeout or cancellation.
            await proc.communicate()


def _event(line: bytes) -> dict:
    try:
        item = json.loads(line)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Malformed Codex event") from exc
    if not isinstance(item, dict):
        raise ValueError("Expected a JSON object from Codex")
    return item


def verify_inventory(result: dict, cwd: Path, skill: Skill, arm: Arm) -> None:
    data = result.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("Missing Codex skill inventory")
    row = data[0]
    if row.get("cwd") != str(cwd) or row.get("errors") != []:
        raise ValueError("Codex discovery failed or reported another workspace")
    skills = row.get("skills")
    if not isinstance(skills, list) or not all(isinstance(s, dict) for s in skills):
        raise ValueError("Invalid Codex skill inventory")
    if arm == "baseline":
        if skills:
            raise ValueError("Baseline contaminated: Codex found unexpected skills")
        return
    expected = cwd / _MANIFEST
    if (
        len(skills) != 1
        or skills[0].get("enabled") is not True
        or skills[0].get("name") != skill.name
        or skills[0].get("path") != str(expected)
    ):
        raise ValueError("Codex did not discover exactly the staged skill")


class Codex:
    name = "codex"

    def __init__(self) -> None:
        exe = shutil.which("codex")
        if not exe:
            raise ValueError("Codex CLI not found on PATH")
        self.exe = str(Path(exe).absolute())
        version = subprocess.run(
            [self.exe, "--version"], capture_output=True, text=True, timeout=10, check=True
        )
        self.version = version.stdout.strip()

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        # skills/list can mark an explicit-only skill enabled even though no
        # ordinary task prompt will advertise it to the model.
        if issue := implicit_issue(skill):
            raise ValueError(issue)
        cwd = base / "work"
        env = isolated_env(base)
        (base / "codex/config.toml").write_text(CONFIG, encoding="utf-8")
        rpc = [
            {
                "method": "initialize",
                "id": 1,
                "params": {"clientInfo": {"name": "skillabl8", "version": version("skillabl8")}},
            },
            {"method": "initialized", "params": {}},
            {"method": "skills/list", "id": 2, "params": {"cwds": [str(cwd)], "forceReload": True}},
        ]
        async with _process([self.exe, "app-server", "--stdio"], cwd, env) as proc:
            assert proc.stdin and proc.stdout
            for msg in rpc:
                proc.stdin.write((json.dumps(msg) + "\n").encode())
            await proc.stdin.drain()
            async for line in proc.stdout:
                response = _event(line)
                if "error" in response:
                    raise ValueError("Codex skills/list failed. Check your Codex CLI version.")
                if response.get("id") == 2 and isinstance(response.get("result"), dict):
                    verify_inventory(response["result"], cwd, skill, arm)
                    return
            raise ValueError("Codex closed before confirming skill visibility")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        env = isolated_env(base)
        key = os.environ.get("CODEX_API_KEY", "").strip()
        if not key:
            raise ValueError("Set CODEX_API_KEY for isolated Codex execution")
        env["CODEX_API_KEY"] = key
        args = [
            self.exe,
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "--model",
            model,
            "--sandbox",
            "workspace-write" if (task.expect.files or task.expect.command) else "read-only",
            "--color",
            "never",
            "-",
        ]
        cwd = base / "work"
        manifest = cwd / _MANIFEST
        trace = ManifestTrace(manifest, cwd=cwd) if manifest.is_file() else None
        async with _process(args, cwd, env) as proc:
            assert proc.stdin and proc.stdout
            proc.stdin.write(task.prompt.encode())
            await proc.stdin.drain()
            proc.stdin.close()
            result = await read_events(proc.stdout, trace=trace)
            if await proc.wait() != 0:
                raise ValueError("codex exec exited unsuccessfully")
            return result


async def read_events(
    lines: AsyncIterator[bytes], *, trace: ManifestTrace | None = None
) -> Completion:
    """Accept a single completed turn. Never grade partial messages or terminal errors."""
    last = None
    usage = None
    async for line in lines:
        event = _event(line)
        if trace is not None:
            trace.observe(event)
        kind = event.get("type")
        if kind in ("error", "turn.failed"):
            raise ValueError(f"Codex {kind}. Check credentials, model and network.")
        if kind == "item.completed":
            item = event.get("item")
            if not isinstance(item, dict):
                raise ValueError("Malformed Codex item")
            if item.get("type") == "agent_message":
                if usage is not None:
                    raise ValueError("Unexpected response after turn completion")
                last = item.get("text")
        if kind == "turn.completed":
            if usage is not None:
                raise ValueError("Multiple completed turns")
            usage = event.get("usage", {})
            if not isinstance(usage, dict):
                raise ValueError("Malformed token usage")
    if usage is None or not isinstance(last, str) or not last.strip():
        raise ValueError("Codex returned no completed turn with a final message")
    skill_read = trace.result if trace is not None else "unknown"
    return Completion(
        answer=last,
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        skill_read=skill_read,
        skill_read_evidence=trace.evidence if trace is not None else None,
    )
