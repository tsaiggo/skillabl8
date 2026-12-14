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


def _reader(command: str, manifest: Path) -> SkillReadEvidence | None:
    # exec_command can override cwd without recording it in the event. A relative
    # path, even one matching the skill's usual location, is ambiguous.
    if not manifest.is_absolute() or "\n" in command or "\r" in command:
        return None
    try:
        args = shlex.split(command)
        if len(args) == 3 and args[0] in _SHELLS and args[1] in ("-c", "-lc"):
            args = shlex.split(args[2])
    except ValueError:
        return None
    if len(args) < 2 or args[-1] != str(manifest):
        return None
    tool, flags = args[0], args[1:-1]
    if tool in ("cat", "/bin/cat", "/usr/bin/cat") and flags in ([], ["--"]):
        return "codex_cat"
    if len(flags) == 2 and flags[0] == "-n":
        if tool in ("sed", "/usr/bin/sed", "/bin/sed") and re.fullmatch(
            r"1,(?:[1-9][0-9]*|\$)p", flags[1]
        ):
            return "codex_sed"
        if tool in ("head", "/usr/bin/head", "/bin/head") and re.fullmatch(
            r"[1-9][0-9]*", flags[1]
        ):
            return "codex_head"
    return None


class ManifestTrace:
    """Snapshot before execution. Never persist raw output, commands or paths."""

    def __init__(self, manifest: Path):
        self._path = manifest
        with manifest.open("rb") as stream:
            self._digest = hashlib.file_digest(stream, "sha256").digest()
        self._phase = "waiting"
        self._read: SkillReadEvidence | None = None
        self._result: SkillRead = "not_observed"

    def _verified(self, item: dict) -> SkillReadEvidence | None:
        if any(item.get(key) for key in _TRUNCATION_FLAGS):
            return None
        output = item.get("aggregated_output")
        command = item.get("command")
        limit = item.get("max_output_tokens")
        if (
            item.get("type") == "command_execution"
            and item.get("status") == "completed"
            and type(item.get("exit_code")) is int
            and item["exit_code"] == 0
            and isinstance(command, str)
            and isinstance(output, str)
        ):
            reader = _reader(command, self._path)
            if reader is None:
                return None
            data = output.encode("utf-8", "surrogatepass")
            # Treat one token per UTF-8 byte as a conservative upper bound.
            if limit is not None and (type(limit) is not int or limit < len(data)):
                return None
            if hashlib.sha256(data).digest() == self._digest:
                return reader
        return None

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
            if kind == "item.completed" and item_type == "agent_message" and self._read:
                self._result = "verified"
        else:
            # Unknown tool protocols, unsupported commands and partial reads can
            # hide real usage. Only confirm a read followed by an agent answer.
            self._result = "unknown"
            if kind == "item.completed" and isinstance(item, dict):
                self._read = self._read or self._verified(item)

    @property
    def evidence(self) -> SkillReadEvidence | None:
        return self._read if self.result == "verified" else None

    @property
    def result(self) -> SkillRead:
        return self._result if self._phase == "done" else "unknown"
