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
from .audit import (
    AuditReport,
    Candidate,
    prepare,
    prepare_try,
    run_audit,
    save_plan,
    save_suite,
    summarize,
)
from .candidates import candidate_skill
from .codex import Codex
from .demo import EXAMPLE, Demo, comparison
from .engine import Experiment, Trial, execute, preflight
from .evidence import classify_tasks
from .export import export_html
from .isolation import check_suite_location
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
    help="Decide which skills to install, keep or remove for each model.",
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


Models = Annotated[
    list[str] | None,
    typer.Option("--model", "-m", metavar="ID", help="Model to test. Repeat for more."),
]
Run = Annotated[bool, typer.Option("--run", help="Allow paid trials on trusted inputs.")]
DryRun = Annotated[
    bool, typer.Option("--dry-run", help="Verify Codex isolation without inference.")
]
Details = Annotated[
    bool, typer.Option("--details", help="Show skipped skills and per-task evidence.")
]
Runs = Annotated[int, typer.Option(min=1, metavar="N", help="Repeats per task and model.")]
MaxTrials = Annotated[
    int, typer.Option(min=1, metavar="N", help="Limit total agent executions across both arms.")
]
Jobs = Annotated[int, typer.Option(min=1, metavar="N", help="Concurrent pairs per skill.")]
Timeout = Annotated[int, typer.Option(min=1, metavar="SEC", help="Seconds per Codex execution.")]


def _validate_mode(models: list[str], run: bool, dry_run: bool, output: Path | None) -> None:
    if run and (dry_run or output):
        raise ValueError("Use --run separately from --dry-run and saving a plan or suite")
    if run and not models:
        raise ValueError("Select a model with --model before using --run")
    Experiment.unique_models(models)


def _finish_audit(
    report: AuditReport,
    candidates: list[Candidate],
    *,
    max_trials: int,
    jobs: int,
    timeout: int,
    data_dir: Path,
    as_json: bool,
    details: bool,
) -> None:
    if report.mode != "plan" and report.trials_per_model:
        if report.mode == "run":
            if report.planned_trials and report.planned_trials > max_trials:
                raise ValueError(
                    f"Planned {report.planned_trials} trials exceed --max-trials {max_trials}. "
                    "Reduce the scope or explicitly raise the limit."
                )
            if not os.getenv("CODEX_API_KEY", "").strip():
                raise ValueError("Set CODEX_API_KEY for live trials or omit --run to plan locally")
        asyncio.run(
            run_audit(
                report,
                candidates,
                Codex(),
                Store(data_dir),
                jobs=jobs,
                trial_timeout=timeout,
                progress=None if as_json else Terminal(stderr=True).line,
            )
        )
    if as_json:
        typer.echo(report.model_dump_json())
    else:
        Terminal().audit(report, details=details)
    if report.failed:
        raise typer.Exit(1)


@app.command(
    "try", cls=Command, short_help="Test a local or public GitHub skill before installing."
)
def try_skill(
    source: Annotated[
        str,
        typer.Argument(
            metavar="SOURCE", help="Directory, SKILL.md or github:owner/repo[/path][@ref]."
        ),
    ],
    model: Models = None,
    suite: Annotated[
        Path | None,
        typer.Option(
            "--suite", "-s", metavar="FILE", help="Use a reviewed suite with targets and controls."
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--save-suite",
            metavar="FILE",
            help="Save the proposed tasks and checks as private JSON.",
        ),
    ] = None,
    sha256: Annotated[
        str | None,
        typer.Option("--sha256", metavar="HASH", help="Require the reviewed skill package hash."),
    ] = None,
    run: Run = False,
    dry_run: DryRun = False,
    details: Details = False,
    runs: Runs = 1,
    max_trials: MaxTrials = 100,
    jobs: Jobs = 1,
    timeout: Timeout = 180,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Plan a trial without installation. GitHub sources download an archive. Only --run calls a model."""
    with _errors():
        models = model or []
        _validate_mode(models, run, dry_run, output)
        tasks = load_suite(suite.expanduser()) if suite else None
        with candidate_skill(source) as skill:
            if sha256 is not None and skill.sha256 != sha256.lower():
                raise ValueError("Skill hash mismatch. Review the candidate again.")
            ref = source if source.startswith("github:") else None
            candidate = prepare_try(skill, tasks, ref, suite_path=suite)
            report = summarize(
                [candidate], [], models, runs, run=run, dry_run=dry_run, purpose="try"
            )
            if output is not None:
                report.saved_suite = save_suite(output, candidate)
            _finish_audit(
                report,
                [candidate],
                max_trials=max_trials,
                jobs=jobs,
                timeout=timeout,
                data_dir=data_dir,
                as_json=as_json,
                details=details,
            )


@app.command(
    "audit", cls=Command, short_help="Check installed skills or compare --from and --to models."
)
def audit(
    roots: Annotated[
        list[Path] | None, typer.Argument(metavar="DIR", help="Skill directories or collections.")
    ] = None,
    plan: Annotated[
        Path | None, typer.Option("--plan", metavar="FILE", help="Reuse a reviewed JSON plan.")
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--save-plan",
            metavar="FILE",
            help="Write tasks and answers to a new private JSON file.",
        ),
    ] = None,
    model: Models = None,
    from_model: Annotated[
        str | None,
        typer.Option("--from", metavar="ID", help="Previous model for an upgrade check."),
    ] = None,
    to_model: Annotated[
        str | None,
        typer.Option("--to", metavar="ID", help="New model for the same tasks and skills."),
    ] = None,
    run: Run = False,
    dry_run: DryRun = False,
    details: Details = False,
    runs: Runs = 1,
    max_trials: MaxTrials = 100,
    jobs: Jobs = 1,
    timeout: Timeout = 180,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Plan a skill audit locally. Paid runs require --run and explicit directories or --plan."""
    with _errors():
        if plan and roots:
            raise ValueError("Choose directories or --plan")
        models = model or []
        upgrade = from_model is not None or to_model is not None
        if upgrade:
            if not from_model or not to_model or from_model == to_model or model:
                raise ValueError("Use --from and --to with two distinct model IDs, without --model")
            models = [from_model, to_model]
        _validate_mode(models, run, dry_run, output)
        if run and not (plan or roots):
            raise ValueError("--run requires explicit directories or --plan")
        candidates, warnings = prepare(roots or default_roots(), plan)
        report = summarize(
            candidates,
            warnings,
            models,
            runs,
            run=run,
            dry_run=dry_run,
            purpose="upgrade" if upgrade else "audit",
        )
        if output is not None:
            report.saved_plan = save_plan(output, candidates)
        _finish_audit(
            report,
            candidates,
            max_trials=max_trials,
            jobs=jobs,
            timeout=timeout,
            data_dir=data_dir,
            as_json=as_json,
            details=details,
        )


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
        tasks = load_suite(suite.expanduser())
        selected = resolve_skill(skill, default_roots())
        check_suite_location(selected, tasks, suite)
        evidence = classify_tasks(selected, tasks)
        agent = Codex()
        plan = Experiment(
            skill=selected,
            suite=tasks,
            task_evidence=evidence,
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
