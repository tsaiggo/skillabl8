"""Assert the information users can recover, independently of borders and layout."""

import json
import os
import re
import select
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8.cli import app
from skillabl8.demo import EXAMPLE

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "results"))
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLUMNS", "80")
    for key in ("NO_COLOR", "FORCE_COLOR", "TTY_COMPATIBLE", "OPENAI_API_KEY", "CODEX_API_KEY"):
        monkeypatch.delenv(key, raising=False)


def test_pipe_preserves_distinct_literal_paths_and_separates_warnings(tmp_path: Path):
    paths = [tmp_path / prefix / "ticket-code" for prefix in ("[red] one", "two")]
    for path in paths:
        path.mkdir(parents=True)
        (path / "SKILL.md").write_bytes((EXAMPLE / "ticket-code/SKILL.md").read_bytes())
    bad = tmp_path / "invalid-manifest"
    bad.mkdir()
    (bad / "SKILL.md").write_text("no front matter")
    result = runner.invoke(app, ["scan", str(tmp_path)], env={"COLUMNS": "44"})
    assert result.exit_code == 0, result.output
    assert all(str(path.resolve()) in result.stdout for path in paths)
    assert bad.name in "".join(result.stderr.split()) and bad.name not in result.stdout
    assert "\x1b" not in result.stdout + result.stderr


@pytest.fixture
def demo() -> dict:
    result = runner.invoke(app, ["demo", "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_narrow_report_keeps_scores_verdict_and_task_ids(demo: dict):
    result = runner.invoke(app, ["report", "--details"], env={"COLUMNS": "44"})
    assert result.exit_code == 0, result.output
    summary = demo["summaries"]["fixture"]
    assert summary["verdict"] in result.stdout.lower()
    assert all(task_id in result.stdout for task_id in summary["per_task"])
    assert re.search(r"33\.3\s*%", result.stdout)
    assert re.search(r"100(?:\.0)?\s*%", result.stdout)
    assert "+66.7" in result.stdout


def test_run_id_and_evidence_are_copyable_from_piped_output(demo: dict):
    history = runner.invoke(app, ["history"])
    assert demo["id"] in history.stdout
    report = runner.invoke(app, ["report", demo["id"]])
    assert report.exit_code == 0, report.output
    assert demo["id"] in report.stdout and demo["evidence"] in report.stdout
    assert Path(demo["evidence"]).is_file()


def _tty_scan(*args: str) -> str:
    """A real terminal exercises color detection before the CLI module is imported."""
    if not hasattr(os, "openpty"):
        pytest.skip("Pseudo-terminal not available")
    master, slave = os.openpty()
    try:
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from skillabl8.cli import app; app()",
                "scan",
                str(EXAMPLE),
                *args,
            ],
            stdout=slave,
            check=True,
            timeout=10,
        )
        chunks = []
        while select.select([master], [], [], 0)[0]:
            chunks.append(os.read(master, 8192))
        return b"".join(chunks).decode()
    finally:
        os.close(slave)
        os.close(master)


def test_no_color_disables_terminal_colors(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NO_COLOR", "1")
    output = _tty_scan()
    assert "ticket-code" in output
    # NO_COLOR permits attributes such as bold and dim, but no foreground or background color.
    for sequence in re.findall(r"\x1b\[([\d;]+)m", output):
        assert not any(30 <= int(n) <= 48 or 90 <= int(n) <= 107 for n in sequence.split(";") if n)


def test_json_stays_machine_readable_on_a_terminal():
    output = _tty_scan("--json")
    assert "\x1b" not in output
    assert json.loads(output)["skills"][0]["name"] == "ticket-code"
