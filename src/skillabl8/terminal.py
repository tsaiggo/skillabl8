"""Rich views for interactive use and readable logs. JSON bypasses this module."""

import os
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from rich.cells import cell_len
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Column
from rich.text import Text

from .advice import Assessment
from .agent import Arm
from .analysis import Summary
from .audit import AuditReport
from .charts import BAD, GOOD, MUTED, WARN, axis, cost_change, distribution, diverging, extent, pp
from .decisions import Decision, Metrics, Upgrade
from .engine import Experiment, Trial
from .skills import Skill
from .store import Report, RunInfo

type Part = str | tuple[str, str] | Text
ACCENT = "bold cyan"
DOT = ("  ·  ", MUTED)
VERDICTS = {"beneficial": ("↑", GOOD), "harmful": ("↓", BAD), "inconclusive": ("◇", WARN)}
ACTIONS = {"install": GOOD, "keep": GOOD, "remove": BAD, "skip": WARN, "review": WARN}
READ_NOTE = (
    "Model delivery unknown. Verified reads confirm process output. "
    "They cannot prove what the model received or used."
)


def _count(n: int, unit: str) -> str:
    suffix = "" if n == 1 else ("es" if unit == "loss" else "s")
    return f"{n} {unit}{suffix}"


def _date(entry: RunInfo) -> str:
    return entry.created[:16].replace("T", " ") + " UTC"


def _metric(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    if 0 < value < 1:
        return f"{value:.2g}{suffix}"
    return f"{value:,.1f}{suffix}" if value % 1 else f"{value:,.0f}{suffix}"


def _change(value: float | None, unit: str) -> str:
    sign = "+" if value is not None and value > 0 else ""
    return f"{sign}{_metric(value)} {unit}"


class Terminal:
    """One output stream. Measure in terminal cells, including wide skill names."""

    def __init__(self, *, stderr: bool = False):
        self.console = Console(
            stderr=stderr,
            markup=False,
            highlight=False,
            color_system=None if "NO_COLOR" in os.environ else "auto",
        )
        self.width = min(92, max(1, self.console.width - 4))

    def line(self, *parts: Part, literal: bool = False) -> None:
        # Never insert a newline into a path or identifier users may paste elsewhere.
        text = Text.assemble(*parts)
        if literal or text.cell_len <= self.width:
            self.console.print("  ", text, sep="", soft_wrap=True)
        else:
            for row in text.wrap(self.console, self.width, overflow="fold"):
                row.rstrip()
                self.console.print("  ", row, sep="", soft_wrap=True)

    def split(self, left: Text, right: Text, *, literal: bool = False) -> None:
        gap = self.width - left.cell_len - right.cell_len
        if gap < 2:
            self.line(left, literal=literal)
            self.line(right)
        else:
            self.line(left, " " * gap, right)

    def rule(self) -> None:
        self.line(("─" * self.width, MUTED))

    def header(self, section: str, status: Text | None = None) -> None:
        self.console.print()
        title = Text.assemble(
            ("▂▄▆  ", "cyan"),
            ("Skill", "bold"),
            ("Abl8", ACCENT),
            ("  /  ", MUTED),
            (section, "bold"),
        )
        if status:
            self.split(title, status)
        else:
            self.line(title)
        self.rule()

    def field(self, label: str, *value: Part, literal: bool = False) -> None:
        if literal and self.width < 43:
            self.line((label, MUTED))
            self.line(*value, literal=True)
            return
        self.line((f"{label:<11}", MUTED), *value, literal=literal)

    def path(self, path: Path) -> str:
        if self.console.is_terminal:
            home = Path.home().resolve()
            if path.is_relative_to(home):
                return str(Path("~") / path.relative_to(home))
        return str(path)

    def scan(self, skills: list[Skill], warnings: list[str]) -> None:
        names = Counter(skill.name for skill in skills)
        duplicates = sum(n > 1 for n in names.values())
        status = Text(_count(len(skills), "skill"), style=ACCENT)
        if warnings:
            status.append(f"  ·  {len(warnings)} skipped", WARN)
        self.header("Inventory", status)
        if not skills:
            self.line("No skills found. Try ", ("skillabl8 scan <directory>", ACCENT))
        else:
            if duplicates:
                self.line(
                    ("!  ", WARN),
                    f"{_count(duplicates, 'duplicate name')}. Select marked skills by path.",
                )
            size = min(32, max(5, *(cell_len(name) for name in names)))
            compact = self.console.is_terminal and self.width < size + 34
            self.line((f"{'Skill':<{size}}  {'SHA-256':12}" + ("" if compact else "  Path"), MUTED))
            for skill in skills:
                duplicate = names[skill.name] > 1
                name = Text(skill.name, style=WARN if duplicate else "bold")
                name.pad_right(max(0, size - name.cell_len))
                row = Text.assemble(
                    name, ("! " if duplicate else "  ", WARN), (skill.sha256[:12], "cyan")
                )
                path = self.path(skill.path)
                if compact or (
                    self.console.is_terminal and row.cell_len + 2 + cell_len(path) > self.width
                ):
                    self.line(row, literal=True)
                    self.line("  ", (path, MUTED), literal=True)
                else:
                    self.line(row, "  ", (path, MUTED), literal=True)
        if warnings:
            errors = Terminal(stderr=True)
            for warning in warnings:
                errors.line(("! Skipped  ", WARN), warning, literal=True)

    def history(self, entries: list[RunInfo]) -> None:
        self.header("History", Text(_count(len(entries), "run"), style=ACCENT))
        if not entries:
            self.line("No saved experiments. Try ", ("skillabl8 demo", ACCENT))
            return
        for i, entry in enumerate(entries):
            if i:
                self.console.print()
            label = Text(entry.skill, "bold")
            if entry.purpose != "eval":
                label.append_text(Text.assemble(DOT, entry.purpose))
            label.append_text(
                Text.assemble(DOT, entry.agent, DOT, (", ".join(entry.models), "cyan"))
            )
            self.split(label, Text(_date(entry), style=MUTED))
            hashes = f"skill {entry.skill_sha256[:8]}  ·  suite {entry.suite_sha256[:8]}"
            self.split(Text(entry.id), Text(hashes, style=MUTED), literal=True)
        self.rule()
        self.line(("Inspect  ", MUTED), "skillabl8 report <run-id> --details")

    def preflight(self, plan: Experiment) -> None:
        self.header("Preflight", Text("✓ Passed", style=GOOD))
        self.field("Agent", plan.agent_version)
        self.field("Models", (", ".join(plan.models), ACCENT))
        self.field("Baseline", ("✓ ", GOOD), "No skills")
        self.field("Enabled", ("✓ ", GOOD), (plan.skill.name, "bold"), (" only", MUTED))
        if plan.task_evidence and plan.task_evidence.warning:
            self.line((plan.task_evidence.warning, WARN))
        self.console.print()
        self.line(
            (_count(plan.count, "trial"), "bold"),
            DOT,
            f"{_count(len(plan.models), 'model')} × {_count(len(plan.suite.tasks), 'task')} × "
            f"{_count(plan.runs, 'repeat')} × 2 arms",
        )
        self.line(("Dry run  ", WARN), "No model was called or run saved.")

    def decision(self, model: str, decision: Decision) -> None:
        self.field(
            "Model", (model, "bold"), DOT, (decision.action.upper(), ACTIONS[decision.action])
        )
        self.field("Why", decision.reason)
        self.field(
            "New cases",
            (decision.effect, VERDICTS[decision.effect][1]),
            DOT,
            pp(decision.target_delta),
        )
        if decision.target_pairs:
            reads = [f"{decision.verified_reads}/{decision.target_pairs} verified"]
            if decision.unknown_reads:
                reads.append(f"{decision.unknown_reads} unknown")
            if decision.not_observed_reads:
                reads.append(f"{decision.not_observed_reads} not observed")
            self.field("Reads", ", ".join(reads))
        else:
            self.field("Reads", "No eligible completed pairs")
        self.field(
            "Avg cost Δ",
            _change(decision.tokens_delta, "tokens"),
            DOT,
            _change(decision.latency_delta_ms, "ms"),
        )

    def upgrade(self, upgrade: Upgrade) -> None:
        self.field(
            "Upgrade",
            (f"{upgrade.from_model} → {upgrade.to_model}", "bold"),
            DOT,
            (upgrade.action.upper(), ACTIONS[upgrade.action]),
        )
        self.field("Change", pp(upgrade.change), DOT, "new − old target lift")
        self.field("Why", upgrade.reason)

    def advice(
        self, result: Assessment, *, details: bool = False, decision: Decision | None = None
    ) -> None:
        if decision is None:
            label = result.recommendation.replace("_", " ").upper()
            color = {"keep": GOOD, "disable": BAD}.get(result.recommendation, WARN)
            self.field("Advice", (label, color), DOT, f"targets {pp(result.targets.delta)}")
        elif result.recommendation == "optimize" or (details and decision.action == "remove"):
            self.field("Evidence", (result.recommendation.upper(), WARN))
        target = result.targets
        if result.decision_targets and result.decision_targets.tasks:
            new = result.decision_targets
            self.field(
                "Eligible",
                pp(new.delta),
                DOT,
                _count(new.tasks, "target"),
                DOT,
                f"p={new.p_value:.4g}" if new.p_value is not None else "p=—",
            )
        self.field(
            "Targets",
            target.verdict,
            DOT,
            f"{target.task_wins}W / {target.task_losses}L / {target.task_ties}T",
            DOT,
            f"p={target.p_value:.4g}" if target.p_value is not None else "p=—",
        )
        if result.controls is not None:
            self.field(
                "Controls",
                pp(result.controls.delta),
                DOT,
                _count(len(result.control_regressions), "regression"),
            )
        self.line(("Process reads on completed pairs", MUTED))
        for label, counts in (("Targets", result.target_reads), ("Controls", result.control_reads)):
            if label == "Controls" and result.controls is None:
                continue
            self.field(
                label,
                f"{counts.verified} verified",
                DOT,
                f"{counts.not_observed} not observed",
                DOT,
                f"{counts.unknown} unknown",
            )
        if decision is None:
            self.field("Why", result.reason)
        if result.control_regressions:
            self.field("Regressed", ("↓ " + ", ".join(result.control_regressions), BAD))
        if result.unverified_changes:
            self.field("Unverified", ", ".join(result.unverified_changes))
        if details:
            for task, reads in result.reads_by_task.items():
                role = "target" if task in result.targets.per_task else "control"
                checks = ", ".join(result.evaluators[task])
                self.line(
                    (task, ACCENT),
                    DOT,
                    role,
                    DOT,
                    checks,
                    DOT,
                    f"reads {reads.verified} verified / {reads.not_observed} not observed / {reads.unknown} unknown",
                )

    def audit(self, report: AuditReport, *, details: bool) -> None:
        plan = "GitHub plan" if any(item.candidate_ref for item in report.skills) else "Local plan"
        title = {"plan": plan, "dry_run": "Preflight", "run": "Results"}[report.mode]
        ready = sum(bool(item.targets) for item in report.skills)
        section = {"try": "Try before installing", "upgrade": "Model upgrade"}.get(
            report.purpose, "Audit"
        )
        self.header(section, Text(title, style=ACCENT))
        self.field(
            "Coverage",
            f"{ready}/{len(report.skills)} testable",
            DOT,
            _count(len(report.warnings), "scan warning"),
        )
        if report.counts:
            for model, counts in report.counts.items():
                row = Text(model, style="bold")
                for action, count in counts.items():
                    row.append_text(
                        Text.assemble(DOT, (f"{count} {action.upper()}", ACTIONS[action]))
                    )
                self.line(row)
        elif report.models:
            self.field("Models", ", ".join(report.models))
        total = report.planned_trials
        self.field(
            "Planned",
            f"{total} trials"
            if total is not None
            else f"{report.trials_per_model} trials per model",
            DOT,
            _count(report.runs, "repeat"),
            DOT,
            "both arms",
        )
        duplicates = Counter(item.name for item in report.skills)
        short = not details and len(report.skills) - ready > 5
        if short:
            groups = Counter(
                (item.status, item.reason) for item in report.skills if not item.targets
            )
            for (status, reason), count in groups.most_common():
                self.line((f"{count} {status.replace('_', ' ')}  ", WARN), reason)
            self.line(("Use --details to list each skipped skill.", MUTED))
        for item in report.skills:
            if short and not item.targets:
                continue
            self.rule()
            self.split(
                Text.assemble((item.name, "bold"), DOT, (item.skill_sha256[:8], MUTED)),
                Text(
                    item.status.replace("_", " "),
                    style=GOOD
                    if item.targets and item.status not in ("incomplete", "not_run")
                    else WARN,
                ),
            )
            if item.candidate_ref:
                self.field("Source", item.candidate_ref, literal=True)
            if report.purpose == "try":
                self.field("SHA-256", item.skill_sha256, literal=True)
            if duplicates[item.name] > 1 and item.path is not None:
                self.field("Directory", self.path(item.path), literal=True)
            if item.upgrade:
                self.upgrade(item.upgrade)
            for model, decision in item.decisions.items():
                self.decision(model, decision)
            if item.targets:
                self.field(
                    "Suite",
                    item.source,
                    DOT,
                    _count(item.targets, "target"),
                    DOT,
                    _count(item.controls, "control"),
                    DOT,
                    ", ".join(item.evaluators),
                )
            if details or item.status != "complete" or item.source != "manual":
                self.line((item.reason, MUTED))
            for model, result in item.assessments.items():
                if len(item.assessments) > 1:
                    self.field("Evidence", (model, "bold"))
                self.advice(result, details=details, decision=item.decisions.get(model))
            if item.run_id:
                self.field("Run", item.run_id, literal=True)
        self.rule()
        if report.saved_plan:
            self.field("Saved", self.path(report.saved_plan), literal=True)
        if report.saved_suite:
            self.field("Saved", self.path(report.saved_suite), literal=True)
        if report.mode == "run" and ready:
            self.line(("Inspect  ", MUTED), "skillabl8 report <run-id> --details")
            self.line((READ_NOTE, MUTED))
            self.line(("Advice applies only to the tested tasks. No skills were changed.", MUTED))
        else:
            self.line(("No model called. ", GOOD), "No installed skills changed.")
            if report.purpose == "try":
                if ready and not report.saved_suite:
                    self.line("Review tasks with ", ("--save-suite suite.json", ACCENT))
                if ready:
                    self.line(
                        "After review, add ",
                        ("--suite <file> --sha256 <hash> -m <model> --run", ACCENT),
                    )
                elif report.skills[0].status == "needs_suite":
                    self.line("Supply target and control tasks with ", ("--suite <file>", ACCENT))
            elif not report.skills:
                self.line("Try ", ("skillabl8 audit <directory>", ACCENT))
            elif not report.saved_plan:
                self.line("Review tasks with ", ("--save-plan plan.json", ACCENT))
            else:
                models = "--from <old> --to <new>" if report.purpose == "upgrade" else "-m <model>"
                self.line("After review, use ", (f"--plan <file> {models} --run", ACCENT))
        if report.warnings:
            errors = Terminal(stderr=True)
            for warning in report.warnings:
                errors.line(("!  ", WARN), warning)

    def report(self, report: Report, *, details: bool) -> None:
        complete = report.status == "complete"
        self.header(
            "Report",
            Text.assemble(
                (f"{report.recorded}/{report.expected} trials   ", MUTED),
                ("✓ complete" if complete else "! incomplete", GOOD if complete else WARN),
            ),
        )
        subtitle = Text.assemble(
            (report.skill, "bold"), DOT, _count(next(iter(report.summaries.values())).tasks, "task")
        )
        if report.agent != "demo":
            subtitle.append_text(Text.assemble(DOT, report.agent))
        self.split(subtitle, Text(_date(report), style=MUTED))
        if report.agent == "demo":
            self.line(("DEMO  ", WARN), "Synthetic data. No model called.")
        elif report.suite_source != "manual":
            self.field("Suite", report.suite_source, DOT, report.suite_sha256[:12])
        if report.candidate_ref:
            self.field("Source", report.candidate_ref, literal=True)
        if report.upgrade:
            self.upgrade(report.upgrade)
        for model, decision in report.decisions.items():
            self.decision(model, decision)
        if report.decisions:
            self.rule()
            self.line(("All tasks", "bold"), DOT, ("including controls", MUTED))
        if len(report.summaries) > 1:
            self.comparison(report.summaries)
        for model, summary in report.summaries.items():
            self.console.print()
            icon, color = VERDICTS[summary.verdict]
            self.split(
                Text(model, style="bold"),
                Text(f"{icon} {summary.verdict.upper()}", style=color),
                literal=True,
            )
            self.rates(summary, report.metrics[model])
            self.outcomes(summary)
            if details:
                self.tasks(summary)
            if report.agent != "demo" and model in report.assessments:
                self.advice(
                    report.assessments[model], details=details, decision=report.decisions.get(model)
                )
        self.rule()
        if report.agent != "demo":
            self.line((READ_NOTE, MUTED))
        self.field("Run", report.id, literal=True)
        self.field("Evidence", (self.path(report.evidence), MUTED), literal=True)
        if report.errors:
            errors = Terminal(stderr=True)
            for message in report.errors[:5]:
                errors.line(("!  ", BAD), message)
            if len(report.errors) > 5:
                errors.line((f"{len(report.errors) - 5} more errors in --json", WARN))

    def plot_row(self, name: str, plot: Text, style: str = "") -> None:
        """Keep the zero axis aligned when a long label needs its own line."""
        label = Text(name, style)
        if label.cell_len + plot.cell_len + 2 > self.width:
            self.line(label, literal=True)
            plot.pad_left(max(0, self.width - plot.cell_len))
            self.line(plot)
        else:
            self.split(label, plot)

    def comparison(self, summaries: dict[str, Summary]) -> None:
        self.console.print()
        self.line(("Pass-rate change", "bold"), DOT, ("Enabled − baseline", MUTED))
        limit = extent(summaries)
        label = min(max(map(cell_len, summaries)), self.width // 3)
        radius = max(5, (self.width - max(label, 6) - 15) // 2)
        self.plot_row("Model", Text.assemble(axis(radius, limit), ("        Δ pp", MUTED)), MUTED)
        for model, summary in summaries.items():
            bar = diverging(summary.delta, radius, limit)
            bar.append(f"{pp(summary.delta):>12}", "bold")
            self.plot_row(model, bar)
        self.rule()

    def rates(self, summary: Summary, metrics: dict[Arm, Metrics]) -> None:
        """Fit two comparable bars. Stack the cost data on smaller terminals."""
        a, b = metrics["baseline"], metrics["enabled"]
        columns = []
        for label, v0, v1, suffix in (
            ("Avg time", a.elapsed_ms, b.elapsed_ms, " ms"),
            ("Tokens in", a.input_tokens, b.input_tokens, ""),
            ("Tokens out", a.output_tokens, b.output_tokens, ""),
        ):
            if v0 is not None or v1 is not None:
                columns.append(
                    (
                        Text(label, MUTED),
                        Text(_metric(v0, suffix)),
                        Text(_metric(v1, suffix)),
                        cost_change(v0, v1),
                    )
                )
        widths = [max(t.cell_len for t in col) + 2 for col in columns]
        space = self.width - 21 - sum(widths)
        inline = space >= 10
        bar_size = max(0, space if inline else self.width - 21)

        def row(text: Text, index: int) -> None:
            if inline:
                for col, width in zip(columns, widths, strict=True):
                    text.append(" " * (width - col[index].cell_len))
                    text.append_text(col[index])
            self.line(text)

        row(Text("Pass rate".ljust(21 + bar_size if inline else 0), MUTED), 0)
        for i, (label, rate) in enumerate(
            (("Baseline", summary.baseline_rate), ("Enabled", summary.enabled_rate))
        ):
            value = f"{rate:.1%}" if rate is not None else "—"
            n = round(bar_size * rate) if rate is not None else 0
            color = ACCENT if i else "bold"
            track = "░" if rate is not None else " "
            row(
                Text.assemble(
                    (f"{label:<11}", color),
                    ("█" * n, "cyan" if i else ""),
                    (track * (bar_size - n), MUTED),
                    (value.rjust(10), color),
                ),
                i + 1,
            )
        row(Text.assemble(("Change", MUTED), (pp(summary.delta).rjust(15 + bar_size), "bold")), 3)
        if not inline:
            for label, before, after, change in columns:
                self.split(
                    Text.assemble(f"{label.plain:<11}", before, (" → ", MUTED), after), change
                )

    def outcomes(self, summary: Summary) -> None:
        p = f"{summary.p_value:.4g}" if summary.p_value is not None else "—"
        pairs = _count(summary.complete_pairs, "pair")
        if summary.incomplete_pairs:
            pairs += f" + {summary.incomplete_pairs} incomplete"
        stats = Text.assemble(pairs, DOT, f"p = {p}")
        counts = Text.assemble(
            (_count(summary.task_wins, "win"), GOOD if summary.task_wins else ""),
            "  ",
            (_count(summary.task_ties, "tie"), MUTED),
            "  ",
            (_count(summary.task_losses, "loss"), BAD if summary.task_losses else ""),
        )
        missing = summary.tasks - summary.task_wins - summary.task_losses - summary.task_ties
        if missing:
            counts.append(f"  {missing} unscored", WARN)
        space = self.width - counts.cell_len - 10
        inline = space >= 8 + stats.cell_len + 2
        # Shorter p-values shouldn't stretch one model's distribution relative to its peers.
        width = min(space - stats.cell_len - 2, max(8, self.width - 61)) if inline else space
        bar = distribution(summary, width if width >= 6 else max(1, self.width - 8))
        if width < 6:
            self.line(("Tasks   ", MUTED), bar)
            self.line(counts)
        else:
            content = Text.assemble(("Tasks   ", MUTED), bar, "  ", counts)
            if inline:
                self.split(content, stats)
            else:
                self.line(content)
        if not inline:
            self.line(stats)
        self.line((summary.reason, MUTED))

    def tasks(self, summary: Summary) -> None:
        self.console.print()
        compact = self.width < 60
        before, after = ("Off", "On") if compact else ("Baseline", "Enabled")
        size = max(
            (len(str(t.complete_pairs)) * 2 + 1 for t in summary.per_task.values()), default=3
        )
        lhs, rhs = max(size, len(before)), max(size, len(after))
        name_size = min(self.width // 3, max(11, max(map(cell_len, summary.per_task), default=0)))
        result_size = 2 if compact else 8
        radius = max(5, (self.width - name_size - lhs - rhs - result_size - 8) // 2)

        def scores(left: str, right: str, bar: Text, result: str, style: str) -> Text:
            return Text.assemble(
                f"{left:>{lhs}} → {right:<{rhs}}  ", bar, (result.rjust(result_size), style)
            )

        heading = scores(before, after, axis(radius, 100), "Δ" if compact else "Result", MUTED)
        self.plot_row("Task · Δ pp", Text(heading.plain, MUTED), MUTED)
        for name, task in summary.per_task.items():
            n = task.complete_pairs
            a, b = task.baseline_passes, task.enabled_passes
            if not n:
                result, style = "—", MUTED
            elif a == b:
                result, style = "= tie", MUTED
            elif b > a:
                result, style = "↑ win", GOOD
            else:
                result, style = "↓ loss", BAD
            left, right = (f"{a}/{n}", f"{b}/{n}") if n else ("—", "—")
            bar = diverging((b - a) / n if n else None, radius, 100)
            self.plot_row(name, scores(left, right, bar, result[0] if compact else result, style))
            if task.incomplete_pairs:
                self.line((f"  ! {task.incomplete_pairs} incomplete", WARN))

    @contextmanager
    def running(self, plan: Experiment) -> Iterator[Callable[[Trial], None]]:
        """Keep the live display on stderr. Log one line per trial in a pipe."""
        self.header("Evaluating", Text(plan.skill.name, style=ACCENT))
        self.field("Run", plan.id, literal=True)
        live = self.console.is_interactive
        compact = self.width < 60
        # Keep the completed count readable even if model IDs are very long.
        count_width = 2 * len(str(plan.count)) + 1
        bar_width = min(24, self.width // 5)
        progress = Progress(
            MofNCompleteColumn(table_column=Column(width=count_width)),
            BarColumn(
                bar_width=bar_width, complete_style="cyan", table_column=Column(width=bar_width)
            ),
            *([] if compact else [TimeElapsedColumn(table_column=Column(width=8))]),
            TextColumn(
                "{task.description}", markup=False, table_column=Column(ratio=1, no_wrap=True)
            ),
            console=self.console,
            expand=True,
            disable=not live,
            transient=True,
            redirect_stdout=False,
            redirect_stderr=False,
        )
        task_id = progress.add_task("Starting", total=plan.count)
        count = 0

        def update(trial: Trial) -> None:
            nonlocal count
            count += 1
            status, style = (
                ("ERROR", BAD)
                if trial.error
                else (("PASS", GOOD) if trial.passed else ("FAIL", WARN))
            )
            label = f"{trial.model}  {trial.task_id} #{trial.repeat}  {trial.arm}"
            if live:
                if compact:
                    label = f"{trial.task_id}  {trial.arm}"
                progress.update(task_id, advance=1, description=f"{status}  {label}", refresh=True)
            else:
                self.line(
                    (f"{count}/{plan.count}  ", MUTED), (f"{status:<7}", style), label, literal=True
                )

        with progress:
            yield update
