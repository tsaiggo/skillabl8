"""End-to-end CLI checks for Phase 1 multi-agent, multi-vendor, --resume, --max-tokens, and --allow-external."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from skillabl8 import cli, providers

runner = CliRunner()


def _run_json(*args: object, code: int = 0) -> dict:
    res = runner.invoke(cli.app, [*map(str, args), "--json"])
    assert res.exit_code == code, (res.stdout, res.stderr, res.exception)
    return json.loads(res.stdout)


def test_try_with_direct_api_agent_and_anthropic_model_runs_without_codex(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-ant-key")
    monkeypatch.delenv("CODEX_API_KEY", raising=False)
    monkeypatch.setattr(cli, "Codex", lambda: (_ for _ in ()).throw(AssertionError("no codex")))

    skill = tmp_path / "csv-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "---\nname: csv-skill\ndescription: Convert CSV to JSON.\n---\nKeep all values as strings.\n"
    )

    def fake_text(model, prompt, *, instructions=None, **kw):
        if "REF-582" in prompt:
            return providers.TextResponse(
                model=model, text="REF-582", input_tokens=20, output_tokens=2
            )
        if instructions:
            # Enabled arm passes CSV conversion.
            import csv
            import io

            rows = [dict(r) for r in csv.DictReader(io.StringIO(prompt.split("\n\n", 1)[1]))]
            return providers.TextResponse(
                model=model, text=json.dumps(rows), input_tokens=40, output_tokens=15
            )
        return providers.TextResponse(model=model, text="[]", input_tokens=30, output_tokens=2)

    monkeypatch.setattr(providers, "request_text", fake_text)
    out = _run_json(
        "try",
        skill,
        "--agent",
        "api",
        "-m",
        "anthropic:claude-sonnet-4-5",
        "--run",
    )
    item = out["skills"][0]
    assert item["status"] == "complete"
    d = item["decisions"]["anthropic:claude-sonnet-4-5"]
    assert d["action"] == "install" and d["confidence"] == "high"
    assert d["verified_reads"] == 6


def test_eval_max_tokens_stops_early_and_resume_finishes_run(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-gem-key")
    monkeypatch.delenv("CODEX_API_KEY", raising=False)

    skill = tmp_path / "echo-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: echo-skill\ndescription: Echo.\n---\nReturn ok.\n")
    suite = tmp_path / "suite.json"
    suite.write_text(
        json.dumps(
            {
                "version": 1,
                "tasks": [
                    {"id": f"t{i}", "prompt": f"Prompt {i}", "expect": {"answer": "ok"}}
                    for i in range(3)
                ],
            }
        )
    )
    calls: list[str] = []

    def fake_text(model, prompt, *, instructions=None, **kw):
        calls.append(prompt)
        return providers.TextResponse(model=model, text="ok", input_tokens=60, output_tokens=40)

    monkeypatch.setattr(providers, "request_text", fake_text)
    partial = _run_json(
        "eval",
        skill,
        "--suite",
        suite,
        "--agent",
        "api",
        "-m",
        "gemini:gemini-2.5-pro",
        "--max-tokens",
        150,
        code=1,
    )
    assert partial["status"] == "incomplete" and partial["recorded"] == 2
    assert len(calls) == 2

    calls.clear()
    resumed = _run_json("eval", "--resume", partial["id"])
    assert resumed["status"] == "complete" and resumed["recorded"] == 6
    assert len(calls) == 4  # Only the 2 remaining pairs ran!


def test_allow_external_flag_unlocks_flagged_frontend_skill_in_cli(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    skill = tmp_path / "design-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "---\nname: design-skill\ndescription: Design responsive landing pages.\n---\n"
        "Optional: run scripts/preview.py to inspect locally.\n"
    )
    blocked = _run_json("audit", skill, "--benchmark", "auto")["skills"][0]
    assert blocked["status"] == "unsupported" and "local_scripts" in blocked["dependencies"]
    allowed = _run_json("audit", skill, "--benchmark", "auto", "--allow-external")["skills"][0]
    assert allowed["status"] == "ready"
    assert allowed["benchmark"]["packs"] == ["frontend"]
    assert "local_scripts" in allowed["dependencies"]
