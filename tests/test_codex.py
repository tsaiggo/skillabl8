import asyncio
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from skillabl8.codex import _process, isolated_env, read_events, verify_inventory
from skillabl8.demo import EXAMPLE
from skillabl8.skills import resolve_skill


async def events(*rows: object) -> AsyncIterator[bytes]:
    for row in rows:
        yield row if isinstance(row, bytes) else json.dumps(row).encode()


MESSAGE = {"type": "item.completed", "item": {"type": "agent_message", "text": "answer"}}
END = {"type": "turn.completed", "usage": {"input_tokens": 19, "output_tokens": 3}}


def test_completed_turn_takes_last_message_and_usage():
    first = {"type": "item.completed", "item": {"type": "agent_message", "text": "starting"}}
    result = asyncio.run(read_events(events(first, MESSAGE, END)))
    assert (result.answer, result.input_tokens, result.output_tokens) == ("answer", 19, 3)
    unknown = asyncio.run(read_events(events(MESSAGE, {"type": "turn.completed"})))
    assert unknown.input_tokens is None and unknown.output_tokens is None


@pytest.mark.parametrize(
    "rows",
    [
        [MESSAGE],
        [END],
        [MESSAGE, {"type": "turn.failed"}, END],
        [MESSAGE, END, {"type": "error"}],
        [MESSAGE, END, END],
        [MESSAGE, END, MESSAGE],
        [MESSAGE, {"type": "turn.completed", "usage": []}],
        [MESSAGE, {"type": "turn.completed", "usage": {"input_tokens": -1}}],
        [MESSAGE, b"bad", END],
        [MESSAGE, [], END],
    ],
)
def test_never_grade_a_partial_or_invalid_turn(rows: list):
    with pytest.raises(ValueError):
        asyncio.run(read_events(events(*rows)))


def test_discovery_requires_only_the_expected_path_and_name(tmp_path: Path):
    skill = resolve_skill(str(EXAMPLE / "ticket-code"), [])
    entry = {
        "name": skill.name,
        "path": str(tmp_path / ".agents/skills/target/SKILL.md"),
        "enabled": True,
    }

    def inventory(*skills):
        return {"data": [{"cwd": str(tmp_path), "skills": list(skills), "errors": []}]}

    verify_inventory(inventory(), tmp_path, skill, "baseline")
    verify_inventory(inventory(entry), tmp_path, skill, "enabled")
    with pytest.raises(ValueError, match="contaminated"):
        verify_inventory(inventory(entry), tmp_path, skill, "baseline")
    for result in (
        {},
        inventory(),
        inventory(entry, entry),
        inventory(dict(entry, enabled=False)),
        inventory(dict(entry, path="/home/user/SKILL.md")),
        inventory(dict(entry, name="other")),
    ):
        with pytest.raises(ValueError):
            verify_inventory(result, tmp_path, skill, "enabled")


def test_isolation_does_not_inherit_login_or_provider_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    secrets = ("CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "SECRET")
    for key in (*secrets, "HOME", "CODEX_HOME"):
        monkeypatch.setenv(key, "must-not-pass-through")
    env = isolated_env(tmp_path)
    assert all(key not in env for key in secrets)
    for key in ["HOME", "CODEX_HOME", "XDG_CONFIG_HOME", "TMPDIR"]:
        assert Path(env[key]).is_relative_to(tmp_path)


def test_timeout_reaps_agent(tmp_path: Path):
    async def run():
        args = [sys.executable, "-c", "import time; time.sleep(20)"]
        proc = None
        with pytest.raises(TimeoutError):
            async with _process(args, tmp_path, isolated_env(tmp_path)) as proc:
                async with asyncio.timeout(0.05):
                    await proc.wait()
        assert proc is not None and proc.returncode is not None

    asyncio.run(run())
