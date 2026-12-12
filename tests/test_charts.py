"""Offline checks for terminal charts, independent of model execution and HTML."""

from pathlib import Path

import pytest
from rich.cells import cell_len

from skillabl8.analysis import Pair, analyze
from skillabl8.charts import axis, cost_change, distribution, diverging, extent, pp
from skillabl8.store import Metrics, Report
from skillabl8.terminal import Terminal


def _pair(task: str, a: bool | None, b: bool | None, repeat: int = 0) -> Pair:
    return Pair(task_id=task, baseline=a, enabled=b, repeat=repeat)


def test_diverging_scale_distinguishes_small_changes_zero_and_missing():
    assert axis(5, 100).plain == "-100 0 +100"
    assert diverging(0.5, 6, 100).plain == "──────│███───"
    assert diverging(-0.5, 6, 100).plain == "───███│──────"
    assert diverging(0, 6, 100).plain == "──────◆──────"
    assert diverging(None, 6, 100).plain == "      ?      "
    for value, tip in ((1e-4, "│▸"), (-1e-4, "◂│")):
        bar = diverging(value, 6, 100)
        assert bar.cell_len == 13 and tip in bar.plain
        assert "0.01 pp" in pp(value)


def test_scale_tracks_maximum_absolute_effect_across_models():
    pairs = [_pair(str(i), True, i != 0) for i in range(12)]
    assert extent({"small": analyze(pairs), "zero": analyze(pairs[1:])}) == 9
    assert extent({"small": analyze(pairs), "larger": analyze(pairs[:3])}) == 35
    assert extent({"zero": analyze(pairs[1:])}) == 100


def test_task_distribution_does_not_count_repeats_or_treat_missing_as_ties():
    summary = analyze(
        [_pair("gain", False, True, i) for i in range(15)]
        + [_pair("tie", False, False), _pair("loss", True, False), _pair("missing", None, False)]
    )
    assert distribution(summary, 12).plain == "███░░░▓▓▓???"
    assert distribution(summary, 13).cell_len == 13


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (None, 10, "—"),
        (5, None, "—"),
        (0, 0, "—"),
        (0, 1, "—"),
        (5, 5, "0.0%"),
        (5, 0, "-100.0%"),
        (160, 200, "+25.0%"),
        (100, 32, "-68.0%"),
    ],
)
def test_cost_change(before: float | None, after: float | None, expected: str):
    assert cost_change(before, after).plain == expected


@pytest.mark.parametrize("width", [44, 80, 120])
def test_rendering_stays_aligned_without_color(width: int, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setenv("COLUMNS", str(width))
    monkeypatch.setenv("NO_COLOR", "1")
    summaries = {
        "短模型": analyze([_pair("card-charge", False, True), _pair("login", True, True)]),
        "longer-model-identifier": analyze(
            [_pair("card-charge", True, False), _pair("login", True, True)]
        ),
        "partial": analyze([_pair("card-charge", None, True), _pair("login", None, None)]),
    }
    report = Report(
        id="0" * 32,
        created="2026-12-12T10:00:00Z",
        agent="demo",
        agent_version="1",
        skill="ticket-code",
        skill_sha256="x",
        suite_sha256="y",
        models=list(summaries),
        status="incomplete",
        expected=12,
        recorded=9,
        evidence=Path("demo.jsonl"),
        summaries=summaries,
        metrics={
            model: {
                "baseline": Metrics(elapsed_ms=400, input_tokens=100, output_tokens=None),
                "enabled": Metrics(elapsed_ms=200, input_tokens=150, output_tokens=None),
            }
            for model in summaries
        },
        errors=[],
    )
    Terminal().report(report, details=True)
    output = capsys.readouterr().out
    assert "\x1b" not in output and "2 unscored" in output
    assert "-50.0%" in output and "+50.0%" in output and "Tokens out" not in output
    assert all(cell_len(line) <= width for line in output.splitlines())
    aligned = [
        cell_len(line.partition("│")[0])
        for line in output.splitlines()
        if "│" in line and "pp" in line
    ]
    assert len(aligned) == 2 and aligned[0] == aligned[1]
    assert "longer-model-identifier" in output
