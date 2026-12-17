"""End-to-end CLI tests for Phase 2: universal blind synthesis and v1 -> v2 comparison."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli, providers
from skillabl8.agent import Arm, Completion
from skillabl8.skills import Skill
from skillabl8.suite import Expectations, Suite, Task

runner = CliRunner()


def _make_skill(root: Path, folder: str, name: str, description: str, body: str) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return d


def _synth_payload(n_targets: int = 6, n_controls: int = 2) -> dict:
    return {
        "targets": [
            {
                "family": f"case-{i}",
                "prompt": f"Draft release note entry #{i} for a database connection fix.",
                "files": {},
                "criteria": [
                    f"Explains user impact of fix #{i}.",
                    "Avoids exposing internal stack traces.",
                ],
            }
            for i in range(1, n_targets + 1)
        ],
        "controls": [
            {
                "family": f"ctrl-{i}",
                "prompt": f"Extract only the PR number from: Merged PR #{400 + i} yesterday.",
                "files": {},
                "criteria": [
                    f"Returns #{400 + i} or {400 + i}.",
                    "Does not add release-note prose.",
                ],
            }
            for i in range(1, n_controls + 1)
        ],
    }


def _objective_suite_file(path: Path, n_targets: int = 6) -> Path:
    tasks = [
        Task(
            id=f"t{i}",
            kind="target",
            prompt=f"SECRET_PROMPT_MARKER_{i}: Solve ticket {i}.",
            expect=Expectations(answer=f"ANS-{i}"),
        )
        for i in range(1, n_targets + 1)
    ]
    tasks.append(
        Task(
            id="c1",
            kind="control",
            prompt="SECRET_CTRL_PROMPT: Return CTRL-1.",
            expect=Expectations(answer="CTRL-1"),
        )
    )
    suite = Suite(version=1, tasks=tasks)
    path.write_text(suite.model_dump_json(indent=2), encoding="utf-8")
    return path


class _CompareStubAgent:
    name = "codex"
    version = "0.114.0"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        m = base / "work/.agents/skills/target/SKILL.md"
        if not m.is_file():
            ans = "CTRL-1" if task.id == "c1" else "SECRET_BASE_WRONG"
            return Completion(answer=ans, skill_read="unknown", input_tokens=120, output_tokens=40)
        is_v2 = "V2_RULES" in m.read_text(encoding="utf-8")
        if is_v2:
            ans = task.expect.answer or "OK"
            return Completion(
                answer=ans,
                skill_read="verified",
                skill_read_evidence="codex_cat",
                input_tokens=160,
                output_tokens=50,
            )
        ans = "CTRL-1" if task.id == "c1" else "SECRET_V1_WRONG"
        return Completion(
            answer=ans,
            skill_read="verified",
            skill_read_evidence="codex_cat",
            input_tokens=200,
            output_tokens=60,
        )


def test_cli_generate_universal_plan_brief_and_live_synthesis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill_dir = _make_skill(
        tmp_path,
        "rel-notes",
        "release-notes",
        "Turn PR commits into crisp user-facing release notes.",
        "# Structure\nGroup fixes and breaking changes.",
    )
    brief_out = tmp_path / "brief.json"
    plan_res = runner.invoke(
        cli.app,
        [
            "generate",
            str(skill_dir),
            "--universal",
            "--save-brief",
            str(brief_out),
            "--json",
        ],
    )
    assert plan_res.exit_code == 0, plan_res.output
    plan = json.loads(plan_res.stdout)
    assert plan["mode"] == "plan"
    assert plan["model_called"] is False
    assert plan["profile"] == "universal"
    assert plan["oracle"] == "blind_rubric"
    assert brief_out.is_file()

    # Terminal rendering in plan mode also succeeds.
    term_res = runner.invoke(cli.app, ["generate", str(skill_dir), "--universal"])
    assert term_res.exit_code == 0
    assert "blind_rubric" in term_res.stdout

    # Live Stage 2 synthesis from saved brief via Anthropic provider.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(
        providers,
        "request_json",
        lambda *a, **kw: ("claude-sonnet-4-5-20250929", _synth_payload(6, 2)),
    )
    suite_out = tmp_path / "universal.json"
    live_res = runner.invoke(
        cli.app,
        [
            "generate",
            str(skill_dir),
            "--universal",
            "--brief",
            str(brief_out),
            "--generator",
            "anthropic:claude-sonnet-4-5",
            "--retries",
            "2",
            "--run",
            "-o",
            str(suite_out),
            "--json",
        ],
    )
    assert live_res.exit_code == 0, live_res.output
    saved = json.loads(live_res.stdout)
    assert saved["mode"] == "saved"
    assert saved["resolved_model"] == "claude-sonnet-4-5-20250929"
    assert suite_out.is_file()

    # The frozen universal suite is accepted directly by `try`.
    try_res = runner.invoke(cli.app, ["try", str(skill_dir), "--suite", str(suite_out), "--json"])
    assert try_res.exit_code == 0, try_res.output
    try_data = json.loads(try_res.stdout)
    assert try_data["skills"][0]["status"] == "ready"
    assert try_data["skills"][0]["targets"] == 6
    assert try_data["skills"][0]["controls"] == 2


def test_cli_generate_rejects_universal_flags_without_universal(tmp_path: Path) -> None:
    skill_dir = _make_skill(tmp_path, "csv-s", "csv-helper", "Convert CSV to JSON.", "# CSV")
    res = runner.invoke(cli.app, ["generate", str(skill_dir), "--modality", "visual"])
    assert res.exit_code == 2


def test_cli_compare_plan_dry_run_live_and_offline_html(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v1_dir = _make_skill(tmp_path, "v1", "router", "Route items.", "V1_RULES")
    v2_dir = _make_skill(tmp_path, "v2", "router", "Route items.", "V2_RULES")
    suite_file = _objective_suite_file(tmp_path / "suite.json", 6)
    data_dir = tmp_path / "data"

    # 1. Plan mode (no model needed, 0 API calls)
    plan_res = runner.invoke(
        cli.app,
        ["compare", str(v1_dir), str(v2_dir), "--suite", str(suite_file), "--json"],
    )
    assert plan_res.exit_code == 0, plan_res.output
    plan = json.loads(plan_res.stdout)
    assert plan["mode"] == "plan"
    assert plan["trials_per_model"] == 21  # 7 tasks x 3 arms

    # 2. Dry-run preflight
    monkeypatch.setattr(cli, "Codex", _CompareStubAgent)
    dry_res = runner.invoke(
        cli.app,
        [
            "compare",
            str(v1_dir),
            str(v2_dir),
            "--suite",
            str(suite_file),
            "-m",
            "gpt-5.4",
            "--dry-run",
            "--json",
        ],
    )
    assert dry_res.exit_code == 0, dry_res.output
    assert json.loads(dry_res.stdout)["dry_run"] is True

    # 3. Max-trials guard
    monkeypatch.setenv("CODEX_API_KEY", "test-key")
    cap_res = runner.invoke(
        cli.app,
        [
            "compare",
            str(v1_dir),
            str(v2_dir),
            "--suite",
            str(suite_file),
            "-m",
            "gpt-5.4",
            "--run",
            "--max-trials",
            "10",
            "--data-dir",
            str(data_dir),
        ],
    )
    assert cap_res.exit_code == 2

    # 4. Live 3-arm comparison + HTML export
    html_out = tmp_path / "compare.html"
    live_res = runner.invoke(
        cli.app,
        [
            "compare",
            str(v1_dir),
            str(v2_dir),
            "--suite",
            str(suite_file),
            "-m",
            "gpt-5.4",
            "--run",
            "--details",
            "--html",
            str(html_out),
            "--data-dir",
            str(data_dir),
            "--json",
        ],
    )
    assert live_res.exit_code == 0, live_res.output
    cmp_data = json.loads(live_res.stdout)
    assert cmp_data["shared_baseline"] is True
    assert cmp_data["comparisons"]["gpt-5.4"]["action"] == "ship_v2"
    assert html_out.is_file()
    html_text = html_out.read_text(encoding="utf-8")
    # Strict privacy check: no raw prompts or raw answers in HTML export!
    assert "SECRET_PROMPT_MARKER" not in html_text
    assert "SECRET_V1_WRONG" not in html_text
    assert "ship_v2" in html_text

    # 5. Offline replay via --from-run / --to-run with terminal view
    off_res = runner.invoke(
        cli.app,
        [
            "compare",
            "--from-run",
            cmp_data["v1_run_id"],
            "--to-run",
            cmp_data["v2_run_id"],
            "--details",
            "--data-dir",
            str(data_dir),
        ],
    )
    assert off_res.exit_code == 0, off_res.output
    assert "SHIP V2" in off_res.stdout
    assert "shared baseline" in off_res.stdout


def test_cli_compare_with_benchmark_and_arg_validation(tmp_path: Path) -> None:
    v1_dir = _make_skill(
        tmp_path, "w1", "prose-helper", "Rewrite and polish technical prose.", "# V1"
    )
    v2_dir = _make_skill(
        tmp_path, "w2", "prose-helper", "Rewrite and polish technical prose.", "# V2"
    )
    res = runner.invoke(
        cli.app,
        ["compare", str(v1_dir), str(v2_dir), "--benchmark", "writing", "--json"],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert data["tasks"] == 8
    assert data["trials_per_model"] == 24  # 8 tasks x 3 arms

    bad = runner.invoke(cli.app, ["compare", "--from-run", "abc"])
    assert bad.exit_code == 2
