"""Command-line entry point. Scanning, grading, execution and reporting live in the core."""

import asyncio
import json
import os
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer
import yaml
from rich.text import Text
from typer.core import TyperArgument, TyperCommand, TyperGroup

from .agent import Agent
from .codex import Codex
from .demo import EXAMPLE, Demo, comparison
from .engine import Experiment, Trial, execute, preflight
from .export import export_html
from .skills import default_roots, resolve_skill, scan
from .store import Report, Store
from .suite import load_suite
from .terminal import ACCENT, MUTED, Terminal


def _help(command: TyperGroup | TyperCommand, ctx) -> None:
    """Use Typer's actual command metadata so flags and defaults stay in sync."""
    view = Terminal()
    root = isinstance(command, TyperGroup)
    view.header(
        "Commands" if root else str(command.name), Text(f"v{version('skillabl8')}", style=MUTED)
    )
    view.line(command.help or "")
    view.console.print()
    usage = " ".join([ctx.command_path, *command.collect_usage_pieces(ctx)])
    view.field("Usage", (usage, "bold"))
    if isinstance(command, TyperGroup):
        view.console.print()
        for name, sub in command.commands.items():
            if not sub.hidden:
                view.line((f"{name:<11}", ACCENT), sub.short_help or sub.help or "")

    view.console.print()
    options = []
    for param in command.get_params(ctx):
        record = param.get_help_record(ctx)
        if record is None:
            continue
        label, description = record
        if isinstance(param, TyperArgument) and param.metavar:
            label = param.metavar
        options.append((label, description))

    width = max(len(label) for label, _ in options) + 2
    for label, description in options:
        help_text, _, metadata = description.partition("  [")
        metadata = metadata.rstrip("]").replace("; ", " · ").replace("env var: ", "$")
        hint = f"  {metadata}" if metadata else ""
        if width + len(help_text) > view.width:
            view.line((label, ACCENT))
            view.line("  ", help_text, (hint, MUTED))
        else:
            view.line((label.ljust(width), ACCENT), help_text, (hint, MUTED))
    if root:
        view.rule()
        view.field(
            "Try it", ("skillabl8 demo", ACCENT), ("  →  ", MUTED), "skillabl8 report --details"
        )


class CommandGroup(TyperGroup):
    def format_help(self, ctx, formatter) -> None:
        _help(self, ctx)


class Command(TyperCommand):
    def format_help(self, ctx, formatter) -> None:
        _help(self, ctx)


app = typer.Typer(
    name="skillabl8",
    cls=CommandGroup,
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,
    help="Compare model performance with and without a local skill.",
)
DataDir = Annotated[
    Path, typer.Option("--data-dir", metavar="DIR", envvar="SKILLABL8_HOME", help="Run storage.")
]
JsonFlag = Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")]
HtmlPath = Annotated[
    Path | None,
    typer.Option("--html", metavar="FILE", help="Save a new interactive offline report."),
]
DEFAULT_DIR = Path("~/.skillabl8")


@app.callback(invoke_without_command=True)
def main(
    show_version: Annotated[
        bool, typer.Option("--version", is_eager=True, help="Show the installed version.")
    ] = False,
) -> None:
    if show_version:
        typer.echo(f"skillabl8 {version('skillabl8')}")
        raise typer.Exit()


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except typer.Exit:
        raise
    except (
        ValueError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        sqlite3.Error,
        yaml.YAMLError,
    ) as exc:
        Terminal(stderr=True).line(("× Error  ", "bold red"), str(exc) or type(exc).__name__)
        raise typer.Exit(2) from exc


@app.command("scan", cls=Command, short_help="Find installed skills and duplicate names.")
def scan_command(
    roots: Annotated[
        list[Path] | None,
        typer.Argument(metavar="DIR", help="Optional directories to search."),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """List local skills, their package fingerprints and source paths."""
    with _errors():
        skills, warnings = scan(roots or default_roots())
        if as_json:
            typer.echo(
                json.dumps(
                    {"skills": [s.model_dump(mode="json") for s in skills], "warnings": warnings}
                )
            )
            return
        Terminal().scan(skills, warnings)


def _display(
    report: Report, as_json: bool, details: bool = False, html: Path | None = None
) -> None:
    exported = export_html(report, html) if html is not None else None
    if as_json:
        typer.echo(report.model_dump_json())
    else:
        view = Terminal()
        view.report(report, details=details)
        if exported:
            view.field("HTML", (view.path(exported), ACCENT), literal=True)
    if report.status != "complete":
        raise typer.Exit(1)


def _run(
    agent: Agent,
    plan: Experiment,
    data_dir: Path,
    as_json: bool,
    dry_run: bool = False,
    *,
    html: Path | None = None,
) -> None:
    store = Store(data_dir)
    if store.root.is_relative_to(plan.skill.path):
        raise ValueError("Run storage must be outside the source skill")
    asyncio.run(preflight(agent, plan.skill))
    if dry_run:
        info = {
            "agent": agent.name,
            "agent_version": agent.version,
            "skill": plan.skill.name,
            "skill_sha256": plan.skill.sha256,
            "suite_sha256": plan.suite.sha256,
            "models": plan.models,
            "tasks": len(plan.suite.tasks),
            "runs": plan.runs,
            "planned_trials": plan.count,
            "baseline": [],
            "enabled": [plan.skill.name],
            "dry_run": True,
        }
        if as_json:
            typer.echo(json.dumps(info))
        else:
            Terminal().preflight(plan)
        return
    progress = (
        nullcontext(None)
        if as_json or agent.name == "demo"
        else Terminal(stderr=True).running(plan)
    )
    with store.record(plan) as save, progress as update:

        def record(trial: Trial) -> None:
            save(trial)
            if update is not None:
                update(trial)

        try:
            asyncio.run(execute(agent, plan, record))
        except ExceptionGroup as exc:
            raise RuntimeError(f"Run interrupted: {exc.exceptions[0]}") from exc
    _display(store.report(plan.id), as_json, html=html)


@app.command("eval", cls=Command, short_help="Run paired Codex trials on one or more models.")
def evaluate(
    skill: Annotated[
        str, typer.Argument(metavar="SKILL", help="Skill name, directory or SKILL.md.")
    ],
    suite: Annotated[
        Path, typer.Option("--suite", "-s", metavar="FILE", help="YAML or JSON task suite.")
    ],
    model: Annotated[
        list[str],
        typer.Option("--model", "-m", metavar="ID", help="Codex model ID. Repeat for more models."),
    ],
    runs: Annotated[int, typer.Option(min=1, metavar="N", help="Repeats per task and model.")] = 1,
    jobs: Annotated[int, typer.Option(min=1, metavar="N", help="Concurrent pairs.")] = 1,
    timeout: Annotated[
        int, typer.Option(min=1, metavar="SEC", help="Seconds per Codex execution.")
    ] = 180,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Verify Codex discovery without calling a model.")
    ] = False,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Run paired Codex trials. Live runs use an API key and may incur charges."""
    with _errors():
        tasks = load_suite(suite)
        selected = resolve_skill(skill, default_roots())
        agent = Codex()
        plan = Experiment(
            skill=selected,
            suite=tasks,
            agent=agent.name,
            agent_version=agent.version,
            models=model,
            runs=runs,
            timeout=timeout,
            jobs=jobs,
        )
        if not dry_run and not os.getenv("CODEX_API_KEY", "").strip():
            raise ValueError(
                "Set CODEX_API_KEY for live trials, or use --dry-run for a free preflight"
            )
        _run(agent, plan, data_dir, as_json, dry_run)


@app.command(cls=Command, short_help="Try a sample offline. No API key needed.")
def demo(
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
    compare: Annotated[
        bool, typer.Option("--compare", help="Compare three simulated models.")
    ] = False,
    html: HtmlPath = None,
) -> None:
    """Exercise the full scoring and storage flow with offline synthetic responses."""
    with _errors():
        if compare:
            simulated, experiment = comparison()
            _run(simulated, experiment, data_dir, as_json, html=html)
            return
        agent = Demo()
        plan = Experiment(
            skill=resolve_skill(str(EXAMPLE / "ticket-code"), []),
            suite=load_suite(EXAMPLE / "suite.yaml"),
            agent=agent.name,
            agent_version=agent.version,
            models=["fixture"],
            runs=1,
            timeout=10,
            jobs=1,
        )
        _run(agent, plan, data_dir, as_json, html=html)


@app.command(cls=Command, short_help="Check the evidence and inspect results by task.")
def report(
    run_id: Annotated[
        str | None, typer.Argument(metavar="RUN_ID", help="Defaults to the most recent run.")
    ] = None,
    details: Annotated[bool, typer.Option("--details", help="Show pass counts per task.")] = False,
    html: HtmlPath = None,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Verify recorded evidence and recompute a saved report."""
    with _errors():
        _display(Store(data_dir).report(run_id), as_json, details, html)


@app.command(cls=Command, short_help="Browse saved experiments and run IDs.")
def history(
    limit: Annotated[
        int, typer.Option("--limit", "-n", min=1, metavar="N", help="Number of recent runs.")
    ] = 20,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Find previous run IDs without running an agent or recomputing results."""
    with _errors():
        entries = Store(data_dir).history(limit)
        if as_json:
            typer.echo(json.dumps([e.model_dump() for e in entries]))
        else:
            Terminal().history(entries)
