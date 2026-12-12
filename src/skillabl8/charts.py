"""Small, fixed-cell Rich plots. The sign and counts remain visible without color."""

from math import ceil

from rich.text import Text

from .analysis import Summary

GOOD = "bold green"
BAD = "bold red"
MUTED = "dim"
WARN = "bold yellow"


def pp(value: float | None) -> str:
    if value is None:
        return "—"
    if value == 0:
        return "0.0 pp"
    if abs(value) < 0.0005:
        return f"{value * 100:+.2g} pp"
    return f"{value * 100:+.1f} pp"


def cost_change(before: float | None, after: float | None) -> Text:
    """The relative change in time or tokens is undefined at a zero baseline."""
    if before is None or after is None or before == 0:
        return Text("—", MUTED)
    if before == after:
        return Text("0.0%", MUTED)
    ratio = (after - before) / before
    label = f"{ratio:+.1%}"
    if len(label) > 9 or abs(ratio) < 0.0005:
        label = f"{ratio * 100:+.2g}%"
    return Text(label, WARN if ratio > 0 else "cyan")


def extent(summaries: dict[str, Summary]) -> int:
    """Fit all models to one outward-rounded scale in percentage points."""
    peak = max((abs(s.delta or 0) for s in summaries.values()), default=0) * 100
    if not peak:
        return 100
    step = 5 if peak > 25 else 1
    return step * ceil(round(peak / step, 10)) or 1


def axis(radius: int, limit: int) -> Text:
    return Text(f"{-limit:<{radius}}0{limit:>+{radius}}", MUTED)


def diverging(delta: float | None, radius: int, limit: int) -> Text:
    """Draw a centered, two-sided plot at the same scale as axis()."""
    if delta is None:
        return Text(" " * radius + "?" + " " * radius, WARN)
    length = min(radius, abs(delta) * 100 / limit * radius)
    n = max(1, round(length)) if delta else 0
    # A tip indicates a non-zero change too small to occupy a whole cell.
    fill = ("◂" if delta < 0 else "▸") if 0 < length < 0.5 else "█" * n
    gap = "─" * (radius - n)
    left = "─" * radius if delta >= 0 else gap
    right = "─" * radius if delta <= 0 else gap
    return Text.assemble(
        (left, MUTED),
        (fill if delta < 0 else "", BAD),
        ("│" if delta else "◆", MUTED),
        (fill if delta > 0 else "", GOOD),
        (right, MUTED),
    )


def distribution(summary: Summary, width: int) -> Text:
    """Draw task outcomes, counting each distinct task exactly once."""
    wins, ties, losses = summary.task_wins, summary.task_ties, summary.task_losses
    missing = summary.tasks - wins - ties - losses
    segments = ((wins, "█", GOOD), (ties, "░", MUTED), (losses, "▓", BAD), (missing, "?", WARN))
    chart = Text()
    total = 0
    for count, glyph, style in segments:
        total += count
        # Round cumulative boundaries so proportional blocks use exactly the available width.
        boundary = round(total * width / summary.tasks) if summary.tasks else 0
        chart.append(glyph * (boundary - len(chart)), style)
    return chart
