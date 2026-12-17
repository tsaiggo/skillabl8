"""Multi-agent adapters (Codex, Claude Code, Direct API) and graded trigger/read traces."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from skillabl8 import agents, claude, providers
from skillabl8.codex import read_events
from skillabl8.codex_trace import ManifestTrace
from skillabl8.engine import Experiment, execute
from skillabl8.skills import resolve_skill
from skillabl8.store import Store
from skillabl8.suite import Expectations, Suite, Task


async def _stream(*rows: dict) -> AsyncIterator[bytes]:
    for row in rows:
        yield (json.dumps(row) + "\n").encode()


def test_codex_trace_supports_relative_paths_chunked_reads_and_native_file_read(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    manifest = work / ".agents/skills/target/SKILL.md"
    manifest.parent.mkdir(parents=True)
    lines = [
        "---\n",
        "name: demo\n",
        "description: Demo skill\n",
        "---\n",
        "Rule 1: preserve zeros.\n",
        "Rule 2: keep UTF-8.\n",
    ]
    full = "".join(lines)
    manifest.write_text(full, encoding="utf-8")

    # 1. Relative path inside known cwd resolves safely to target SKILL.md.
    start = {"type": "turn.started"}
    msg = {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}
    end = {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}}
    rel_cmd = {
        "type": "item.completed",
        "item": {
            "type": "command_execution",
            "command": "cat .agents/skills/target/SKILL.md",
            "status": "completed",
            "exit_code": 0,
            "aggregated_output": full,
        },
    }
    res = asyncio.run(
        read_events(_stream(start, rel_cmd, msg, end), trace=ManifestTrace(manifest, cwd=work))
    )
    assert (res.skill_read, res.skill_read_evidence) == ("verified", "codex_cat")

    # 2. Multi-chunk line-range reads covering 100% verify as codex_chunked.
    chunk1 = {
        "type": "item.completed",
        "item": {
            "type": "command_execution",
            "command": f"sed -n '1,4p' {manifest}",
            "status": "completed",
            "exit_code": 0,
            "aggregated_output": "".join(lines[:4]),
        },
    }
    chunk2 = {
        "type": "item.completed",
        "item": {
            "type": "command_execution",
            "command": f"sed -n '5,6p' {manifest}",
            "status": "completed",
            "exit_code": 0,
            "aggregated_output": "".join(lines[4:]),
        },
    }
    res_chunked = asyncio.run(
        read_events(
            _stream(start, chunk1, chunk2, msg, end), trace=ManifestTrace(manifest, cwd=work)
        )
    )
    assert (res_chunked.skill_read, res_chunked.skill_read_evidence) == (
        "verified",
        "codex_chunked",
    )

    # 3. Single complete-line range chunk covering < 100% reports partial read (not unknown).
    res_partial = asyncio.run(
        read_events(_stream(start, chunk1, msg, end), trace=ManifestTrace(manifest, cwd=work))
    )
    assert (res_partial.skill_read, res_partial.skill_read_evidence) == ("partial", "codex_chunked")

    # 4. Native file_read tool item also verifies full reads.
    native = {
        "type": "item.completed",
        "item": {
            "type": "file_read",
            "path": ".agents/skills/target/SKILL.md",
            "status": "completed",
            "content": full,
        },
    }
    res_native = asyncio.run(
        read_events(_stream(start, native, msg, end), trace=ManifestTrace(manifest, cwd=work))
    )
    assert (res_native.skill_read, res_native.skill_read_evidence) == ("verified", "codex_read")


def test_claude_stream_parser_tracks_native_read_and_skill_tool_calls(tmp_path: Path) -> None:
    work = tmp_path / "work"
    manifest = work / ".claude/skills/target/SKILL.md"
    manifest.parent.mkdir(parents=True)
    body = "---\nname: target-skill\ndescription: Demo\n---\nInstructions.\n"
    manifest.write_text(body, encoding="utf-8")

    # Native Read tool reading SKILL.md -> verified (claude_read).
    events = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_1",
                        "name": "Read",
                        "input": {"file_path": ".claude/skills/target/SKILL.md"},
                    }
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_1",
                        "content": body,
                        "is_error": False,
                    }
                ]
            },
        },
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "final-answer",
            "usage": {"input_tokens": 55, "output_tokens": 12},
        },
    ]
    res = asyncio.run(
        claude.read_stream(
            _stream(*events),
            trace=claude.ClaudeTrace(manifest, cwd=work, skill_name="target-skill"),
        )
    )
    assert res.answer == "final-answer"
    assert (res.input_tokens, res.output_tokens) == (55, 12)
    assert (res.skill_read, res.skill_read_evidence) == ("verified", "claude_read")

    # Native Skill tool invocation -> verified (claude_skill).
    skill_events = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_2",
                        "name": "Skill",
                        "input": {"skill": "target-skill"},
                    }
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_2",
                        "content": body,
                        "is_error": False,
                    }
                ]
            },
        },
        {"type": "result", "subtype": "success", "is_error": False, "result": "via-skill"},
    ]
    res_skill = asyncio.run(
        claude.read_stream(
            _stream(*skill_events),
            trace=claude.ClaudeTrace(manifest, cwd=work, skill_name="target-skill"),
        )
    )
    assert (res_skill.skill_read, res_skill.skill_read_evidence) == ("verified", "claude_skill")

    # No tool calls -> not_observed.
    plain = [{"type": "result", "subtype": "success", "is_error": False, "result": "no-read"}]
    res_none = asyncio.run(
        claude.read_stream(
            _stream(*plain),
            trace=claude.ClaudeTrace(manifest, cwd=work, skill_name="target-skill"),
        )
    )
    assert (res_none.skill_read, res_none.skill_read_evidence) == ("not_observed", None)


def test_direct_api_agent_runs_isolated_paired_experiment_and_persists_in_store(
    tmp_path: Path, monkeypatch
) -> None:
    skill_dir = tmp_path / "echo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: echo-skill\ndescription: Prefix answers with OK.\n---\nAlways answer OK.\n"
    )
    skill = resolve_skill(str(skill_dir), [])
    suite = Suite(
        version=1,
        tasks=[
            Task(id="t1", prompt="Say hello", expect=Expectations(answer="OK")),
            Task(id="c1", kind="control", prompt="Return 1", expect=Expectations(answer="1")),
        ],
    )
    seen = []

    def fake_text(model, prompt, *, instructions=None, **kw):
        seen.append((model, prompt, instructions))
        if "Return 1" in prompt:
            return providers.TextResponse(model=model, text="1", input_tokens=20, output_tokens=2)
        ans = "OK" if instructions and "Always answer OK." in instructions else "hello"
        return providers.TextResponse(model=model, text=ans, input_tokens=30, output_tokens=4)

    monkeypatch.setattr(providers, "request_text", fake_text)
    agent = agents.build_agent("api")
    plan = Experiment(
        skill=skill,
        suite=suite,
        agent=agent.name,
        agent_version=agent.version,
        models=["anthropic:claude-sonnet-4-5"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    store = Store(tmp_path / "records")
    with store.record(plan) as save:
        asyncio.run(execute(agent, plan, save))
    report = store.report(plan.id)
    assert report.status == "complete"
    assert report.summaries["anthropic:claude-sonnet-4-5"].wins == 1
    assert report.assessments["anthropic:claude-sonnet-4-5"].target_reads.verified == 1
    assert sum(inst is None for _, _, inst in seen) == 2
    assert sum(inst is not None for _, _, inst in seen) == 2
