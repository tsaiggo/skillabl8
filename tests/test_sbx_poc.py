"""Guardrails for the disposable VM probe. These tests never launch sbx."""

import io
import json
import tarfile
from pathlib import Path
from subprocess import CompletedProcess

import pytest


@pytest.fixture
def poc(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from tools.sbx_poc import guest, verify

    return guest, verify


@pytest.mark.parametrize("enabled", [False, True])
def test_only_enabled_arm_receives_the_fixture(poc, tmp_path, enabled):
    _, verify = poc
    marker = tmp_path / "host-only"
    marker.write_text("must stay outside")
    payload = verify.payload("codex", "enabled" if enabled else "baseline", marker)
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        expected = {"guest.py", "mock_model.py", "probe.json"}
        if enabled:
            expected.add("SKILL.md")
        assert set(tar.getnames()) == expected
    assert b"must stay outside" not in payload


def test_host_secrets_and_login_output_are_not_forwarded(poc, monkeypatch):
    _, verify = poc
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-forward")
    monkeypatch.setenv("CODEX_API_KEY", "do-not-forward")

    def run(command, **kwargs):
        assert "do-not-forward" not in kwargs["env"].values()
        return CompletedProcess(command, 0, b"", b"Logged in using an API key - do-not-print")

    monkeypatch.setattr(verify.subprocess, "run", run)
    assert verify.codex_login([]) == "api-key"
    assert verify.Probe("sbx").call("version") == ""


def test_reject_shadowed_builtin_and_wrong_target_path(poc, tmp_path):
    guest, _ = poc
    path = tmp_path / "SKILL.md"
    builtins = [{"id": key, "path": f"skill://{key}/SKILL.md"} for key in guest.OC_BUILTINS]
    target = {"id": "ticket-code", "path": str(path)}
    guest.verify([*builtins, target], "opencode", path, True)
    with pytest.raises(RuntimeError, match="inventory"):
        guest.verify([*builtins, target], "opencode", tmp_path / "other/SKILL.md", True)
    builtins[0]["path"] = "/home/agent/.agents/skills/browser/SKILL.md"
    with pytest.raises(RuntimeError, match="inventory"):
        guest.verify(builtins, "opencode", path, False)


def test_codex_read_is_not_proven_by_a_correct_answer_and_partial_output(poc):
    guest, verify = poc
    item = {
        "type": "command_execution",
        "command": f"cat {verify.MANIFEST}",
        "exit_code": 0,
        "status": "completed",
        "aggregated_output": "Duplicate payment → FIN-4",
    }
    events = [
        {"type": "item.completed", "item": item},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "FIN-4"}},
        {"type": "turn.completed"},
    ]
    with pytest.raises(RuntimeError, match="read not verified"):
        guest.validate_events("codex", events, verify.MANIFEST, verify.MANIFEST.read_bytes())


@pytest.mark.parametrize("failure", ["auth", "network", "mount"])
def test_unsafe_guest_is_deleted_before_payload_runs(poc, tmp_path, failure):
    _, verify = poc
    running = {"unrelated"}

    class Fake(verify.Probe):
        def call(self, *args, **kwargs):
            if args[0] == "ls":
                return json.dumps([{"name": name} for name in running])
            if args[0] == "create":
                assert "--skills=off" in args and "--static-mcp=none" in args
                assert args[args.index("--deny-network") + 1] == "**"
                running.add(args[2])
                return ""
            if args[0] == "inspect":
                return json.dumps(
                    {
                        "name": args[1],
                        "agent": "opencode",
                        "host_mounts": ["/workspace"] if failure == "mount" else [],
                        "runtime_mounts": [],
                        "mcp_mode": "static",
                        "mcp_servers": [],
                        "auth_mode": "configured" if failure == "auth" else "none · openai",
                    }
                )
            if args[0] == "policy":
                return json.dumps({"allowed": True})
            if args[0] == "rm":
                running.remove(args[-1])
                return ""
            pytest.fail(f"unexpected command {args[0]}")

    with pytest.raises(RuntimeError, match="credentials|network denial|mounts"):
        Fake("sbx").trial("opencode", "enabled", tmp_path)
    assert running == {"unrelated"}
