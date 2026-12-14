import asyncio
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from skillabl8.codex import Codex, _process, isolated_env, read_events, verify_inventory
from skillabl8.codex_trace import ManifestTrace
from skillabl8.demo import EXAMPLE
from skillabl8.policy import implicit_issue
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


@pytest.mark.parametrize(
    "policy",
    [
        "policy:\n  allow_implicit_invocation: false",
        "policy:\n  allow_implicit_invocation: 'true'",
        "policy: {allow_implicit_invocation: 1}",
        "policy: {allow_implicit_invocation: on}",
        "policy: {allow_implicit_invocation: null}",
        "policy: {allow_implicit_invocation: false, allow_implicit_invocation: true}",
        "policy: {allow_implicit_invocation: false}\npolicy: {}",
        "policy: {<<: {allow_implicit_invocation: false}}",
        "policy: false",
        "policy: []",
        "policy: null",
        "policy: [PRIVATE_POLICY",
        "[]",
        "",
        "value: " + "v" * (256 * 1024),
    ],
    ids=[
        "explicit-only",
        "quoted",
        "number",
        "yaml-legacy-boolean",
        "null-value",
        "duplicate-flag",
        "duplicate-policy",
        "merge",
        "boolean-policy",
        "list-policy",
        "null-policy",
        "malformed",
        "list",
        "empty",
        "oversize",
    ],
)
def test_policy_refuses_explicit_only_and_ambiguous_skill_metadata(manifest: Path, policy: str):
    config = manifest.parent / "agents/openai.yaml"
    config.parent.mkdir()
    config.write_text(policy)
    issue = implicit_issue(resolve_skill(str(manifest), []))
    assert issue and "agents/openai.yaml" in issue
    assert "PRIVATE_POLICY" not in issue


@pytest.mark.parametrize(
    "policy",
    [
        None,
        "interface:\n  display_name: Demo",
        "policy: {}",
        "policy:\n  allow_implicit_invocation: true",
    ],
)
def test_policy_allows_absent_and_enabled_implicit_invocation(manifest: Path, policy: str | None):
    if policy is not None:
        config = manifest.parent / "agents/openai.yaml"
        config.parent.mkdir()
        config.write_text(policy)
    assert implicit_issue(resolve_skill(str(manifest), [])) is None


def test_codex_check_stops_explicit_only_before_starting_discovery(manifest: Path, tmp_path: Path):
    config = manifest.parent / "agents/openai.yaml"
    config.parent.mkdir()
    config.write_text("policy:\n  allow_implicit_invocation: false\n")
    agent = Codex.__new__(Codex)
    with pytest.raises(ValueError, match="allow_implicit_invocation"):
        asyncio.run(agent.check(tmp_path, resolve_skill(str(manifest), []), "enabled"))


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


START = {"type": "turn.started"}
CONTENTS = "---\nname: demo\ndescription: Echo\n---\n秘密\n"


def command_item(command: str, **changes: object) -> dict:
    item = {
        "type": "command_execution",
        "command": command,
        "status": "completed",
        "exit_code": 0,
        "aggregated_output": CONTENTS,
    }
    return {"type": "item.completed", "item": {**item, **changes}}


@pytest.fixture
def manifest(tmp_path: Path) -> Path:
    path = tmp_path / "SKILL.md"
    path.write_bytes(CONTENTS.encode())
    return path


@pytest.mark.parametrize("shell", ["cat {path}", """/bin/zsh -lc 'cat -- "{path}"'"""])
def test_confirmed_read_is_scoped_to_snapshot_and_logs_no_payload(manifest: Path, shell: str):
    trace = ManifestTrace(manifest)
    manifest.write_text("changed after staging")
    command = command_item(shell.format(path=manifest))
    result = asyncio.run(read_events(events(START, command, MESSAGE, END), trace=trace))
    assert (result.skill_read, result.skill_read_evidence) == ("verified", "codex_cat")
    assert str(manifest) not in result.model_dump_json() and "秘密" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("command", "changes"),
    [
        ("cat {path}", {"aggregated_output": CONTENTS.rstrip()}),
        ("cat {path}", {"aggregated_output": "changed after staging"}),
        ("cat {path}", {"status": "failed"}),
        ("cat {path}", {"exit_code": 1}),
        ("cat {path}", {"exit_code": False}),
        ("cat {path}", {"type": "mcp_tool_call"}),
        ("cat {path}", {"truncated": True}),
        ("cat {path}", {"is_truncated": True}),
        ("cat {path}", {"output_truncated": True}),
        ("cat {path}", {"aggregated_output_truncated": True}),
        ("cat {path}", {"max_output_tokens": 1}),
        ("cat {path}", {"max_output_tokens": 0}),
        ("cat {path}", {"max_output_tokens": "bad"}),
        ("cat {path}.backup", {}),
        ("cat SKILL.md", {}),
        ("cat .agents/skills/target/SKILL.md", {}),
        ("cat {path} | head", {}),
        ("echo cat {path}", {}),
        ("/bin/zsh -lc 'echo cat {path}'", {}),
        ("false && cat {path} || echo ok", {}),
        ("cat {path} && cat other", {}),
        ("cat '{path}", {}),
        ("cat\n{path}", {}),
        ("head {path}", {}),
    ],
)
def test_ambiguous_or_spoofed_events_are_unknown(manifest: Path, command: str, changes: dict):
    trace = ManifestTrace(manifest)
    manifest.write_text("changed after staging")
    item = command_item(command.format(path=manifest), **changes)
    result = asyncio.run(read_events(events(START, item, MESSAGE, END), trace=trace))
    assert (result.skill_read, result.skill_read_evidence) == ("unknown", None)


def test_visibility_and_an_agent_claim_are_not_a_read(manifest: Path):
    claim = {"type": "item.completed", "item": {"type": "agent_message", "text": f"cat {manifest}"}}
    rows = [{"type": "thread.started"}, START, claim, END]
    result = asyncio.run(read_events(events(*rows), trace=ManifestTrace(manifest)))
    assert (result.skill_read, result.skill_read_evidence) == ("not_observed", None)
    assert asyncio.run(read_events(events(*rows))).skill_read == "unknown"


@pytest.mark.parametrize("size", [4096, 4097, 84104, 300_000])
def test_verified_process_output_needs_the_whole_snapshot_at_any_size(manifest: Path, size: int):
    contents = "ñ" * 2048 + "x" * (size - 4096)
    manifest.write_bytes(contents.encode())
    for output, flags, expected in [
        (contents, {}, "verified"),
        (contents[:-1], {}, "unknown"),
        (contents[:-1] + "z", {}, "unknown"),
        (contents, {"output_truncated": True}, "unknown"),
    ]:
        item = command_item(f"cat {manifest}", aggregated_output=output, **flags)
        result = asyncio.run(
            read_events(events(START, item, MESSAGE, END), trace=ManifestTrace(manifest))
        )
        assert result.skill_read == expected
        assert result.skill_read_evidence == ("codex_cat" if expected == "verified" else None)
        assert contents not in result.model_dump_json()


def test_incomplete_or_out_of_turn_traces_cannot_verify_usage(manifest: Path):
    command = command_item(f"cat {manifest}")
    for rows in [
        [MESSAGE, END],
        [command, START, MESSAGE, END],
        [START, START, command, MESSAGE, END],
        [START, {"type": "thread.started"}, command, MESSAGE, END],
        [START, {**command, "type": "item.started"}, MESSAGE, END],
        [START, MESSAGE, command, END],
        [START, MESSAGE, END, command],
        [START, {"type": "unexpected_tool"}, MESSAGE, END],
        [START, {"type": []}, MESSAGE, END],
    ]:
        result = asyncio.run(read_events(events(*rows), trace=ManifestTrace(manifest)))
        assert (result.skill_read, result.skill_read_evidence) == ("unknown", None)


@pytest.mark.parametrize(
    ("shell", "method"),
    [
        ("sed -n '1,220p' {path}", "codex_sed"),
        ("/usr/bin/head -n 100 {path}", "codex_head"),
        ("/bin/zsh -lc 'sed -n 1,100p {path}'", "codex_sed"),
    ],
)
def test_full_snapshot_required_even_with_range_readers(manifest: Path, shell: str, method: str):
    for output in [CONTENTS, CONTENTS[:-2]]:
        command = command_item(shell.format(path=manifest), aggregated_output=output)
        result = asyncio.run(
            read_events(events(START, command, MESSAGE, END), trace=ManifestTrace(manifest))
        )
        if output == CONTENTS:
            assert (result.skill_read, result.skill_read_evidence) == ("verified", method)
        else:
            assert (result.skill_read, result.skill_read_evidence) == ("unknown", None)
