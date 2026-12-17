"""Conservative target-read evidence from one Codex exec --json stream."""

import hashlib
import re
import shlex
from pathlib import Path

from .agent import SkillRead, SkillReadEvidence

# These events only describe process output. Codex can still shorten the tool
# result before the next model request, regardless of the size of the manifest.
_TRUNCATION_FLAGS = ("truncated", "is_truncated", "output_truncated", "aggregated_output_truncated")

_SHELLS = {
    f"{directory}/{shell}" for directory in ("/bin", "/usr/bin") for shell in ("sh", "bash", "zsh")
}


def _matches_manifest(raw_path: str, manifest: Path, cwd: Path | None) -> bool:
    if raw_path == str(manifest):
        return True
    if cwd is None or not raw_path or "\n" in raw_path or "\r" in raw_path:
        return False
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate.resolve() == manifest.resolve()
    try:
        resolved = (cwd / candidate).resolve()
    except OSError:
        return False
    return resolved == manifest.resolve()


def _reader(
    command: str, manifest: Path, cwd: Path | None
) -> tuple[SkillReadEvidence, bool] | None:
    """Return (evidence_kind, is_range_reader) for a recognized single-file read command."""
    if not manifest.is_absolute() or "\n" in command or "\r" in command:
        return None
    try:
        args = shlex.split(command)
        if len(args) == 3 and args[0] in _SHELLS and args[1] in ("-c", "-lc"):
            args = shlex.split(args[2])
    except ValueError:
        return None
    if len(args) < 2 or not _matches_manifest(args[-1], manifest, cwd):
        return None
    tool, flags = args[0], args[1:-1]
    if tool in ("cat", "/bin/cat", "/usr/bin/cat") and flags in ([], ["--"]):
        return ("codex_cat", False)
    if len(flags) == 2 and flags[0] == "-n":
        if tool in ("sed", "/usr/bin/sed", "/bin/sed") and re.fullmatch(
            r"[1-9][0-9]*,(?:[1-9][0-9]*|\$)p", flags[1]
        ):
            return ("codex_sed", True)
        if tool in ("head", "/usr/bin/head", "/bin/head") and re.fullmatch(
            r"[1-9][0-9]*", flags[1]
        ):
            return ("codex_head", True)
    return None


def _line_aligned_span(full: bytes, chunk: bytes) -> tuple[int, int] | None:
    """Match a complete-line contiguous slice of the snapshot (rejects mid-line truncation)."""
    if not chunk:
        return None
    idx = full.find(chunk)
    while idx != -1:
        end = idx + len(chunk)
        starts_line = idx == 0 or full[idx - 1 : idx] == b"\n"
        ends_line = end == len(full) or full[end - 1 : end] == b"\n"
        if starts_line and ends_line:
            return (idx, end)
        idx = full.find(chunk, idx + 1)
    return None


def _covers_all(spans: list[tuple[int, int]], total: int) -> bool:
    if not spans or total <= 0:
        return False
    merged_end = 0
    for start, end in sorted(spans):
        if start > merged_end:
            return False
        if end > merged_end:
            merged_end = end
    return merged_end >= total


class ManifestTrace:
    """Snapshot before execution. Never persist raw output, commands or paths."""

    def __init__(self, manifest: Path, *, cwd: Path | None = None):
        self._path = manifest
        self._cwd = cwd
        self._bytes = manifest.read_bytes()
        self._digest = hashlib.sha256(self._bytes).digest()
        self._phase = "waiting"
        self._read: SkillReadEvidence | None = None
        self._partial: SkillReadEvidence | None = None
        self._spans: list[tuple[int, int]] = []
        self._result: SkillRead = "not_observed"

    def _record_output(
        self, data: bytes, evidence: SkillReadEvidence, *, allow_range: bool
    ) -> None:
        if hashlib.sha256(data).digest() == self._digest:
            self._read = self._read or evidence
            return
        if allow_range and (span := _line_aligned_span(self._bytes, data)):
            self._spans.append(span)
            if _covers_all(self._spans, len(self._bytes)):
                self._read = self._read or (
                    "codex_read" if evidence == "codex_read" else "codex_chunked"
                )
            else:
                self._partial = self._partial or (
                    "codex_read" if evidence == "codex_read" else "codex_chunked"
                )

    def _inspect_item(self, item: dict) -> None:
        if any(item.get(key) for key in _TRUNCATION_FLAGS):
            return
        item_type = item.get("type")
        if item_type in ("file_read", "read_file"):
            raw_path = item.get("path") or item.get("file_path")
            content = item.get("content") or item.get("output")
            if (
                item.get("status") in (None, "completed")
                and isinstance(raw_path, str)
                and isinstance(content, str)
                and _matches_manifest(raw_path, self._path, self._cwd)
            ):
                data = content.encode("utf-8", "surrogatepass")
                self._record_output(data, "codex_read", allow_range=True)
            return
        output = item.get("aggregated_output")
        command = item.get("command")
        limit = item.get("max_output_tokens")
        if (
            item_type == "command_execution"
            and item.get("status") == "completed"
            and type(item.get("exit_code")) is int
            and item["exit_code"] == 0
            and isinstance(command, str)
            and isinstance(output, str)
        ):
            parsed = _reader(command, self._path, self._cwd)
            if parsed is None:
                return
            evidence, is_range = parsed
            data = output.encode("utf-8", "surrogatepass")
            # Treat one token per UTF-8 byte as a conservative upper bound.
            if limit is not None and (type(limit) is not int or limit < len(data)):
                return
            self._record_output(data, evidence, allow_range=is_range)

    def observe(self, event: dict) -> None:
        kind = event.get("type")
        item = event.get("item")
        item_type = item.get("type") if isinstance(item, dict) else None
        if self._phase == "waiting":
            # Codex may emit model-metadata warnings before turn.started.
            if kind == "turn.started":
                self._phase = "active"
            elif kind != "thread.started" and not (
                kind == "item.completed" and item_type == "error"
            ):
                self._phase = "invalid"
        elif self._phase != "active" or kind in ("thread.started", "turn.started"):
            self._phase = "invalid"
        elif kind == "turn.completed":
            self._phase = "done"
        elif self._result == "verified":
            return
        elif kind in ("item.started", "item.completed") and item_type in (
            "agent_message",
            "reasoning",
        ):
            if kind == "item.completed" and item_type == "agent_message":
                if self._read:
                    self._result = "verified"
                elif self._partial:
                    self._result = "partial"
        else:
            # Unknown tool protocols, unsupported commands and partial reads can
            # hide real usage. Only confirm a read followed by an agent answer.
            self._result = "unknown"
            if kind == "item.completed" and isinstance(item, dict):
                self._inspect_item(item)

    @property
    def evidence(self) -> SkillReadEvidence | None:
        if self.result == "verified":
            return self._read
        if self.result == "partial":
            return self._partial
        return None

    @property
    def result(self) -> SkillRead:
        return self._result if self._phase == "done" else "unknown"
