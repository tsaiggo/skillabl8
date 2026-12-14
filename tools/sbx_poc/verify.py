"""Exercise real CLI tools in disposable local Docker Sandboxes with a scripted model."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from uuid import uuid4

HERE = Path(__file__).resolve().parent
MANIFEST = HERE.parents[1] / "src/skillabl8/example/ticket-code/SKILL.md"
BOOTSTRAP = """set -eu
umask 077
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
cd "$d"
tar -xf -
if [ -f python.tgz ]; then
    tar -xzf python.tgz
    timeout 150 ./bin/python3.13 guest.py
else
    timeout 150 python3 guest.py
fi
"""
HOSTS = ("api.openai.com", "chatgpt.com", "opencode.ai")
SAFE_ENV = ("HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "LANG", "LC_ALL")


def host_env() -> dict[str, str]:
    return {key: os.environ[key] for key in SAFE_ENV if key in os.environ}


def opencode_runtime(folder: Path) -> bytes:
    """The Docker OpenCode image has no Python. Stage a clean Linux runtime via uv."""
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x86_64"}[platform.machine()]
    selector = f"cpython-3.13-linux-{arch}-gnu"
    subprocess.run(
        [
            "uv",
            "--no-config",
            "python",
            "install",
            "--no-bin",
            "--install-dir",
            str(folder),
            selector,
        ],
        env=host_env(),
        check=True,
        timeout=240,
    )
    runtime = (folder / selector).resolve()
    if not runtime.is_relative_to(folder.resolve()):
        raise RuntimeError("unexpected Python installation")
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz", compresslevel=1) as archive:
        archive.add(runtime / "bin/python3.13", arcname="bin/python3.13")
        archive.add(runtime / "lib/python3.13", arcname="lib/python3.13")
    return stream.getvalue()


def codex_login(command: list[str]) -> str:
    """Record the mechanism only. Never return the raw output of login status."""
    env = host_env()
    if not command and "CODEX_HOME" in os.environ:
        env["CODEX_HOME"] = os.environ["CODEX_HOME"]
    try:
        status = subprocess.run(
            [*command, "codex", "login", "status"],
            env=env,
            capture_output=True,
            input=b"",
            timeout=30,
        )
    except FileNotFoundError:
        return "unavailable"
    message = (status.stdout + status.stderr).lower()
    if status.returncode == 1 and b"not logged in" in message:
        return "logged-out"
    if not status.returncode:
        if b"logged in using chatgpt" in message:
            return "chatgpt"
        if b"logged in using an api key" in message:
            return "api-key"
    return "unknown"


def payload(agent: str, arm: str, marker: Path, runtime: bytes | None = None) -> bytes:
    """Stream only test programs, probe settings, and (enabled only) the public fixture."""
    files = {p: (HERE / p).read_bytes() for p in ("guest.py", "mock_model.py")}
    if agent == "opencode" and runtime is not None:
        files["python.tgz"] = runtime
    settings = {"agent": agent, "arm": arm, "host_marker": str(marker)}
    if arm == "enabled":
        files["SKILL.md"] = MANIFEST.read_bytes()
        settings["digest"] = hashlib.sha256(files["SKILL.md"]).hexdigest()
    files["probe.json"] = json.dumps(settings).encode()
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
    return stream.getvalue()


class Probe:
    def __init__(self, sbx: str):
        self.sbx = sbx
        self.runtime: bytes | None = None

    def call(self, *args: str, data: bytes = b"", seconds: int = 60) -> str:
        proc = subprocess.run(
            [self.sbx, "--no-input", *args],
            input=data,
            env={**host_env(), "ABL8_HOST_CANARY": "synthetic-only"},
            capture_output=True,
            timeout=seconds,
        )
        # "policy check" uses exit code 1 for an explicit deny. Validate the
        # JSON decision, sandbox identity and destination before relying on it.
        denied = args[:3] == ("policy", "check", "network") and proc.returncode == 1
        if proc.returncode and not denied:
            # Don't print agent logs, request bodies, credentials, or signed download URLs.
            error = proc.stderr.decode(errors="replace")
            if "not signed in" in error:
                reason = "sign in with sbx login first"
            elif "not been initialized" in error:
                reason = "local sbx network policy needs initialization"
            elif match := re.search(r"^RuntimeError: ([\w .-]{1,100})$", error, re.M):
                reason = match[1]
            else:
                reason = "inspect the local Docker Sandboxes diagnostics"
            raise RuntimeError(f"sbx {args[0]} exited {proc.returncode}, {reason}")
        return proc.stdout.decode()

    def names(self) -> set[str]:
        return {item["name"] for item in json.loads(self.call("ls", "--format", "json"))}

    def exercise(self, name: str, agent: str, arm: str, marker: Path) -> dict:
        info = json.loads(self.call("inspect", name, "--json"))
        if (
            info["name"] != name
            or info["agent"] != agent
            or info["host_mounts"] != []
            or info["runtime_mounts"] != []
            or info["mcp_mode"] != "static"
            or info["mcp_servers"] != []
        ):
            raise RuntimeError("unexpected sandbox mounts, MCP servers or agent")
        if info.get("auth_mode") != "none · openai":
            raise RuntimeError("expected a sandbox without configured OpenAI credentials")
        login = None
        if agent == "codex":
            login = codex_login([self.sbx, "--no-input", "exec", "--no-progress", name])
            if login != "logged-out":
                raise RuntimeError("could not confirm a logged-out Codex guest")
        for host in HOSTS:
            verdict = json.loads(
                self.call("policy", "check", "network", "--sandbox", name, host, "--json")
            )
            if (
                verdict.get("allowed") is not False
                or verdict.get("deny_kind") != "explicit"
                or verdict.get("target") != host + ":443"
                or verdict.get("context") != "sandbox:" + name
            ):
                raise RuntimeError(f"network denial not verified for {host}")
        result = json.loads(
            self.call(
                "exec",
                "--no-progress",
                "-i",
                name,
                "sh",
                "-c",
                BOOTSTRAP,
                data=payload(agent, arm, marker, self.runtime),
                seconds=200,
            )
        )
        validate_result(result, agent, arm)
        result["sbx_auth_mode"] = info["auth_mode"]
        if login:
            result["codex_login"] = login
        result["denied_hosts"] = list(HOSTS)
        result["image_digest"] = info["image_digest"]
        result["host_mounts"] = info["host_mounts"]
        result["mcp_servers"] = info["mcp_servers"]
        result["sandbox_id"] = info["id"]
        return result

    def trial(self, agent: str, arm: str, marker: Path) -> dict:
        name = f"abl8-{agent}-{arm}-{uuid4().hex[:10]}"
        print(f"{name}  creating local sandbox", file=sys.stderr, flush=True)
        if name in self.names():
            raise RuntimeError("sandbox name collision")
        started = monotonic()
        try:
            self.call(
                "create",
                "--name",
                name,
                "--skills=off",
                "--static-mcp=none",
                "--deny-network",
                "**",
                "--cpus",
                "2",
                "--memory",
                "3g",
                agent,
                seconds=1200,
            )
            created = monotonic()
            result = self.exercise(name, agent, arm, marker)
            finished = monotonic()
        finally:
            if name in self.names():
                self.call("rm", "--force", name, seconds=120)
                if name in self.names():
                    raise RuntimeError(f"cleanup not confirmed for {name}")
        result["removed"] = True
        result["seconds"] = {
            "create": round(created - started, 2),
            "probe": round(finished - created, 2),
            "cleanup": round(monotonic() - finished, 2),
        }
        return result


def validate_result(result: dict, agent: str, arm: str) -> None:
    enabled = arm == "enabled"
    tool = {"codex": "codex_cat", "opencode": "opencode_skill"}[agent]
    if (
        (result["agent"], result["arm"]) != (agent, arm)
        or result["contamination_rejected"] is not True
        or result["host_marker_visible"] is not False
        or result["host_env_canary_forwarded"] is not False
        or result["preflight_model_requests"] != 0
        or result["fixture_sha256"]
        != (hashlib.sha256(MANIFEST.read_bytes()).hexdigest() if enabled else None)
        or result["catalog"]["user_skills"] != (["ticket-code"] if enabled else [])
        or result["read_evidence"] != (tool if enabled else None)
        or result["stub_requests"].get("matched", 0) != int(enabled)
        or result["fixture_answer"] != ("FIN-4" if enabled else "STUB-NO-SKILL")
    ):
        raise RuntimeError("mismatched or incomplete isolation evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sbx", default="sbx", help="Path to the official sbx binary")
    parser.add_argument("--harness", choices=["codex", "opencode"], help="Default: test both")
    args = parser.parse_args()
    probe = Probe(args.sbx)
    agents = [args.harness] if args.harness else ["codex", "opencode"]
    started = monotonic()
    report = {
        "sbx": probe.call("version").strip(),
        "model": "scripted-loopback",
        "started_utc": datetime.now(UTC).isoformat(),
        "trials": [],
    }
    if "codex" in agents:
        report["host_codex_before"] = codex_login([])
    with tempfile.TemporaryDirectory() as folder:
        marker = Path(folder).resolve() / "host-only"
        marker.write_text("synthetic host marker")
        for agent in agents:
            if agent == "opencode":
                probe.runtime = opencode_runtime(marker.parent / "python")
            baseline = probe.trial(agent, "baseline", marker)
            enabled = probe.trial(agent, "enabled", marker)
            if (
                baseline["version"] != enabled["version"]
                or baseline["image_digest"] != enabled["image_digest"]
                or baseline["sandbox_id"] == enabled["sandbox_id"]
                or baseline["catalog"]["builtins"] != enabled["catalog"]["builtins"]
            ):
                raise RuntimeError(
                    "expected independent guests with identical image, version and built-ins"
                )
            report["trials"].extend([baseline, enabled])
        if marker.read_text() != "synthetic host marker":
            raise RuntimeError("host marker changed")
    if "codex" in agents:
        report["host_codex_after"] = codex_login([])
        if report["host_codex_before"] != report["host_codex_after"]:
            raise RuntimeError("host Codex login status changed")
    report["host_marker_unchanged"] = True
    report["elapsed_seconds"] = round(monotonic() - started, 2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
