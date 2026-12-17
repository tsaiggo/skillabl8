"""Layer 2 opt-in execution sandbox (hardened Docker container or isolated local subprocess)."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import SerializerFunctionWrapHandler, model_serializer

from .suite import SandboxCheck, StrictModel, Suite

type SandboxMode = Literal["off", "docker", "local"]

DEFAULT_DOCKER_IMAGE = "python:3.13-slim"
_MAX_OUTPUT_BYTES = 256 * 1024
_MAX_HTML_BYTES = 1_048_576
_SECRET_ENV_RE = re.compile(
    r"(?:KEY|TOKEN|SECRET|PASS|CREDENTIAL|AUTH|COOKIE|AWS_|GITHUB_|OPENAI_|ANTHROPIC_|CODEX_|GEMINI_|GOOGLE_)",
    re.I,
)


class SandboxResult(StrictModel):
    backend: Literal["docker", "local"]
    image: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    stdout_matched: bool = True
    passed: bool
    captured_html: str | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.image is None:
            data.pop("image", None)
        if not self.timed_out:
            data.pop("timed_out", None)
        if self.captured_html is None:
            data.pop("captured_html", None)
        return data


def sandbox_status() -> dict[str, object]:
    """Probe Layer 2 sandbox backends locally without running untrusted workloads."""
    exe = shutil.which("docker")
    docker_version: str | None = None
    docker_ready = False
    if exe:
        try:
            proc = subprocess.run(
                [exe, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                docker_ready = True
                docker_version = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            docker_ready = False
    return {
        "docker_installed": bool(exe),
        "docker_available": docker_ready,
        "docker_version": docker_version,
        "local_available": True,
        "default_image": DEFAULT_DOCKER_IMAGE,
    }


def suite_needs_sandbox(suite: Suite | None) -> bool:
    return bool(suite and any(t.expect.command is not None for t in suite.tasks))


def require_sandbox(suite: Suite | None, mode: SandboxMode) -> None:
    """Enforce explicit --sandbox opt-in before any trial when a suite runs commands."""
    if mode not in ("off", "docker", "local"):
        raise ValueError("Invalid --sandbox mode. Choose off, docker or local.")
    if not suite_needs_sandbox(suite):
        return
    if mode == "off":
        raise ValueError(
            "Suite contains sandbox command checks. Explicitly opt in with "
            "--sandbox docker (recommended) or --sandbox local."
        )
    if mode == "docker":
        info = sandbox_status()
        if not info["docker_available"]:
            raise ValueError(
                "Docker daemon is unavailable for --sandbox docker. Start Docker or opt in with --sandbox local."
            )


def _stage_work(work: Path, target: Path) -> None:
    """Copy workspace contents into a fresh sandbox stage, excluding staged agent skills."""

    def ignore(_dir: str, names: list[str]) -> set[str]:
        skipped: set[str] = set()
        for name in names:
            if name in (".agents", ".claude"):
                skipped.add(name)
        return skipped

    shutil.copytree(work, target, symlinks=False, ignore=ignore, dirs_exist_ok=True)


def _capture_html(stage: Path, rel_path: str | None) -> str | None:
    if rel_path is None:
        return None
    base = stage.resolve()
    target = (base / rel_path).resolve()
    if not target.is_relative_to(base) or not target.is_file() or target.is_symlink():
        return None
    if target.stat().st_size > _MAX_HTML_BYTES:
        raise ValueError(f"Captured HTML exceeds 1 MiB: {rel_path}")
    return target.read_bytes().decode("utf-8")


def _sanitized_env(home: Path, tmp: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if _SECRET_ENV_RE.search(k):
            continue
        if k in ("PATH", "LANG", "LC_ALL", "TERM", "TZ", "PYTHONUTF8"):
            env[k] = v
    env.setdefault("PATH", "/usr/bin:/bin:/usr/local/bin")
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp)
    env["NO_COLOR"] = "1"
    return env


def docker_command(stage: Path, check: SandboxCheck) -> tuple[list[str], str]:
    """Construct hardened, network-isolated Docker invocation."""
    image = check.image or DEFAULT_DOCKER_IMAGE
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/@-]{0,127}", image):
        raise ValueError("Invalid sandbox Docker image name.")
    exe = shutil.which("docker") or "docker"
    cmd = [
        exe,
        "run",
        "--rm",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=128m",
        "--memory=512m",
        "--cpus=1",
        "--pids-limit=128",
        "-v",
        f"{stage}:/work:rw",
        "-w",
        "/work",
        image,
        "sh",
        "-c",
        check.run,
    ]
    return cmd, image


def _prepare_stage(
    folder: str, work: Path, check: SandboxCheck, mode: Literal["docker", "local"]
) -> tuple[Path, list[str], dict[str, str] | None, Path, str | None]:
    root = Path(folder).resolve()
    stage = root / "work"
    stage.mkdir()
    _stage_work(work, stage)
    if mode == "docker":
        argv, image = docker_command(stage, check)
        return stage, argv, None, root, image
    home = root / "home"
    tmp = root / "tmp"
    home.mkdir()
    tmp.mkdir()
    return stage, ["sh", "-c", check.run], _sanitized_env(home, tmp), stage, None


async def run_sandbox_check(
    work: Path,
    check: SandboxCheck,
    *,
    mode: Literal["docker", "local"],
) -> SandboxResult:
    """Execute one declarative SandboxCheck against a fresh copy of the trial workspace."""
    with TemporaryDirectory(prefix="skillabl8-sandbox-") as folder:
        stage, argv, env, cwd, image = _prepare_stage(folder, work, check, mode)

        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        timed_out = False
        stdout_bytes = b""
        try:
            async with asyncio.timeout(check.timeout):
                out, _err = await proc.communicate()
                stdout_bytes = out[:_MAX_OUTPUT_BYTES]
        except TimeoutError:
            timed_out = True
            proc.kill()
            try:
                await proc.wait()
            except ProcessLookupError:
                pass

        exit_code = None if timed_out else proc.returncode
        stdout_text = stdout_bytes.decode("utf-8", errors="replace")
        stdout_matched = all(phrase in stdout_text for phrase in check.stdout_contains)
        captured = None if timed_out else _capture_html(stage, check.capture_html)
        html_ok = check.capture_html is None or captured is not None
        passed = not timed_out and exit_code == check.exit_code and stdout_matched and html_ok
        return SandboxResult(
            backend=mode,
            image=image,
            exit_code=exit_code,
            timed_out=timed_out,
            stdout_matched=stdout_matched,
            passed=passed,
            captured_html=captured,
        )
