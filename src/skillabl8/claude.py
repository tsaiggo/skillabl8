"""Run Claude Code CLI from an isolated profile with native tool-call read tracing."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

from .agent import Arm, Completion, SkillRead, SkillReadEvidence
from .codex import _event, _process, isolated_env
from .codex_trace import _covers_all, _line_aligned_span, _matches_manifest, _reader
from .policy import implicit_issue
from .skills import Skill
from .suite import Task

_SOURCE_SKILL_DIR = Path(".agents/skills/target")
_CLAUDE_SKILL_DIR = Path(".claude/skills/target")


class ClaudeTrace:
    """Track Read, Skill, and Bash reads of the staged target SKILL.md in Claude stream-json."""

    def __init__(self, manifest: Path, *, cwd: Path, skill_name: str):
        self._path = manifest
        self._cwd = cwd
        self._skill_name = skill_name
        self._bytes = manifest.read_bytes()
        self._digest = hashlib.sha256(self._bytes).digest()
        self._pending: dict[str, tuple[SkillReadEvidence, bool]] = {}
        self._spans: list[tuple[int, int]] = []
        self._read: SkillReadEvidence | None = None
        self._partial: SkillReadEvidence | None = None
        self._saw_tool = False

    def _record_tool_use(self, block: dict) -> None:
        self._saw_tool = True
        tool_id = block.get("id")
        name = block.get("name")
        inp = block.get("input")
        if not isinstance(tool_id, str) or not isinstance(name, str) or not isinstance(inp, dict):
            return
        if name == "Read":
            fp = inp.get("file_path") or inp.get("path")
            if isinstance(fp, str) and (
                _matches_manifest(fp, self._path, self._cwd)
                or _matches_manifest(fp, self._cwd / _SOURCE_SKILL_DIR / "SKILL.md", self._cwd)
            ):
                self._pending[tool_id] = ("claude_read", True)
        elif name == "Skill":
            target = inp.get("skill") or inp.get("name")
            if isinstance(target, str) and target.strip() in (self._skill_name, "target"):
                self._pending[tool_id] = ("claude_skill", True)
        elif name == "Bash":
            cmd = inp.get("command")
            if isinstance(cmd, str):
                parsed = _reader(cmd, self._path, self._cwd) or _reader(
                    cmd, self._cwd / _SOURCE_SKILL_DIR / "SKILL.md", self._cwd
                )
                if parsed is not None:
                    self._pending[tool_id] = parsed

    def _record_tool_result(self, block: dict) -> None:
        tool_id = block.get("tool_use_id")
        if not isinstance(tool_id, str) or tool_id not in self._pending:
            return
        evidence, allow_range = self._pending.pop(tool_id)
        if block.get("is_error") is True:
            return
        raw = block.get("content")
        if isinstance(raw, list):
            parts = [
                p.get("text", "")
                for p in raw
                if isinstance(p, dict) and isinstance(p.get("text"), str)
            ]
            text = "\n".join(parts)
        elif isinstance(raw, str):
            text = raw
        else:
            return
        data = text.encode("utf-8", "surrogatepass")
        if evidence == "claude_skill" and (
            hashlib.sha256(data).digest() == self._digest or self._bytes in data
        ):
            self._read = self._read or "claude_skill"
            return
        if hashlib.sha256(data).digest() == self._digest or (
            evidence == "claude_read" and self._bytes in data
        ):
            self._read = self._read or evidence
            return
        if allow_range and (span := _line_aligned_span(self._bytes, data)):
            self._spans.append(span)
            if _covers_all(self._spans, len(self._bytes)):
                self._read = self._read or evidence
            else:
                self._partial = self._partial or evidence

    def observe(self, event: dict) -> None:
        kind = event.get("type")
        msg = event.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if kind == "assistant" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self._record_tool_use(block)
        elif kind == "user" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    self._record_tool_result(block)

    @property
    def result(self) -> SkillRead:
        if self._read is not None:
            return "verified"
        if self._partial is not None:
            return "partial"
        return "unknown" if self._saw_tool else "not_observed"

    @property
    def evidence(self) -> SkillReadEvidence | None:
        if self._read is not None:
            return self._read
        if self._partial is not None:
            return self._partial
        return None


async def read_stream(
    lines: AsyncIterator[bytes], *, trace: ClaudeTrace | None = None
) -> Completion:
    """Accept one completed Claude Code stream-json run."""
    answer: str | None = None
    in_tok: int | None = None
    out_tok: int | None = None
    async for raw in lines:
        if not raw.strip():
            continue
        event = _event(raw)
        if trace is not None:
            trace.observe(event)
        if event.get("type") == "result":
            if event.get("is_error") is True or event.get("subtype") not in (None, "success"):
                raise ValueError("Claude Code returned an error turn. Check credentials and model.")
            text = event.get("result")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Claude Code returned no final answer.")
            answer = text
            usage = event.get("usage")
            if isinstance(usage, dict):
                i, o = usage.get("input_tokens"), usage.get("output_tokens")
                in_tok = i if type(i) is int and i >= 0 else None
                out_tok = o if type(o) is int and o >= 0 else None
    if answer is None:
        raise ValueError("Claude Code closed before completing the turn.")
    return Completion(
        answer=answer,
        input_tokens=in_tok,
        output_tokens=out_tok,
        skill_read=trace.result if trace is not None else "unknown",
        skill_read_evidence=trace.evidence if trace is not None else None,
    )


class ClaudeCode:
    name = "claude"

    def __init__(self) -> None:
        exe = shutil.which("claude")
        if not exe:
            raise ValueError("Claude Code CLI not found on PATH")
        self.exe = str(Path(exe).absolute())
        out = subprocess.run(
            [self.exe, "--version"], capture_output=True, text=True, timeout=10, check=True
        )
        self.version = out.stdout.strip() or "claude"

    def _stage_claude_skill(self, base: Path) -> Path | None:
        cwd = base / "work"
        src = cwd / _SOURCE_SKILL_DIR
        dst = cwd / _CLAUDE_SKILL_DIR
        if src.is_dir() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst, symlinks=True)
        manifest = dst / "SKILL.md"
        return manifest if manifest.is_file() else None

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        if issue := implicit_issue(skill):
            raise ValueError(issue)
        cwd = base / "work"
        staged = self._stage_claude_skill(base)
        if arm == "baseline":
            if staged is not None or (cwd / _SOURCE_SKILL_DIR).exists():
                raise ValueError("Baseline contaminated: unexpected skill staged.")
            return
        if staged is None or not staged.is_file():
            raise ValueError("Claude Code workspace is missing the staged target skill.")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        env = isolated_env(base)
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not key:
            raise ValueError("Set ANTHROPIC_API_KEY for isolated Claude Code execution")
        env["ANTHROPIC_API_KEY"] = key
        cwd = base / "work"
        manifest = self._stage_claude_skill(base)
        skill_name = "target"
        if manifest is not None:
            for line in manifest.read_text(encoding="utf-8-sig").splitlines():
                if line.lower().startswith("name:"):
                    skill_name = line.split(":", 1)[1].strip().strip("'\"") or "target"
                    break
        trace = (
            ClaudeTrace(manifest, cwd=cwd, skill_name=skill_name) if manifest is not None else None
        )
        args = [
            self.exe,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            model,
            "--setting-sources",
            "project",
            "--no-session-persistence",
            "--permission-mode",
            "acceptEdits" if task.expect.files else "plan",
        ]
        async with _process(args, cwd, env) as proc:
            assert proc.stdin and proc.stdout
            proc.stdin.write(task.prompt.encode())
            await proc.stdin.drain()
            proc.stdin.close()
            result = await read_stream(proc.stdout, trace=trace)
            if await proc.wait() != 0:
                raise ValueError("claude exited unsuccessfully")
            return result
