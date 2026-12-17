"""Command-line entry point. Scanning, grading, execution and reporting live in the core."""

import asyncio
import json
import os
import secrets
import shlex
import sqlite3
import subprocess
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer
import yaml
from rich.text import Text
from typer.core import TyperArgument, TyperCommand, TyperGroup

from . import providers
from .agent import Agent
from .agents import build_agent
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
from .author import frozen_info, inspect_author
from .author_review import visual_review_path
from .benchmarks import benchmark_info, catalog, describe, suggest, validate_benchmark
from .candidates import candidate_skill
from .capabilities import TRACKS, TrackId, classify, classify_tracks
from .codex import Codex
from .compare import (
    compare_runs,
    execute_compare,
    preflight_compare,
    prepare_compare_plans,
    resolve_compare_suite,
)
from .demo import EXAMPLE, Demo, comparison, populate_workbench_demo
from .engine import Experiment, Trial, TrialKey, execute, preflight
from .evidence import classify_tasks
from .export import export_compare_html, export_html
from .importers import import_suite
from .isolation import check_suite_location
from .sandbox import SandboxMode, sandbox_status
from .skills import default_roots, resolve_skill, scan
from .store import Report, Store
from .suite import load_suite
from .terminal import ACCENT, MUTED, Terminal
from .workbench import (
    build_snapshot,
    create_workbench_server,
    detect_lan_ip,
    export_workbench_html,
)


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
BenchmarkOption = Annotated[
    list[str] | None,
    typer.Option(
        "--benchmark",
        metavar="PACK",
        help="Use shared tasks. Repeat for multiple packs or use auto alone.",
    ),
]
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


TrackOption = Annotated[
    str | None,
    typer.Option(
        "--track",
        metavar="TRACK",
        help="Filter by primary track: knowledge, workflow, visual, prose, tooling or meta.",
    ),
]


def _parse_track(track: str | None) -> TrackId | None:
    if track is None:
        return None
    clean = track.strip().lower()
    if clean not in TRACKS:
        raise ValueError(
            "Invalid --track. Choose knowledge, workflow, visual, prose, tooling or meta."
        )
    return clean  # type: ignore[return-value]


@app.command("scan", cls=Command, short_help="Find installed skills and duplicate names.")
def scan_command(
    roots: Annotated[
        list[Path] | None,
        typer.Argument(metavar="DIR", help="Optional directories to search."),
    ] = None,
    track: TrackOption = None,
    as_json: JsonFlag = False,
) -> None:
    """List local skills, their tracks, package fingerprints and source paths."""
    with _errors():
        selected_track = _parse_track(track)
        skills, warnings = scan(roots or default_roots())
        if selected_track is not None:
            skills = [s for s in skills if classify_tracks(s)[0] == selected_track]
        authors = {s.path: info for s in skills if (info := inspect_author(s).info)}
        if as_json:
            rows = []
            for s in skills:
                row = s.model_dump(mode="json")
                tags = classify(s)
                primary_track, all_tracks = classify_tracks(s, capabilities=tags)
                row.update(
                    track=primary_track,
                    tracks=all_tracks,
                    capabilities=tags,
                    suggested_benchmarks=suggest(tags),
                )
                if s.path in authors:
                    row["author_evals"] = authors[s.path].model_dump()
                rows.append(row)
            typer.echo(json.dumps({"skills": rows, "warnings": warnings}))
            return
        Terminal().scan(skills, warnings, authors)


@app.command(
    "benchmarks", cls=Command, short_help="Inspect shared tasks and available graders offline."
)
def benchmarks(
    show: Annotated[
        str | None,
        typer.Option(
            "--show", metavar="PACK", help="Show public prompts, answers and criteria for one pack."
        ),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """List shared benchmarks, capability labels and grading routes. No skill files are read."""
    with _errors():
        data = describe(show, show=True) if show is not None else catalog()
        if as_json:
            typer.echo(json.dumps(data, ensure_ascii=False))
            return
        view = Terminal()
        view.header("Benchmarks")
        if show is None and data.get("tracks"):
            view.line(("Evaluation Tracks", "bold"))
            for t in data["tracks"]:
                view.line(
                    (f"{t['id']:<10}", ACCENT),
                    f" {t['title']}  ·  internalization: {t['internalization_risk']}",
                )
            view.console.print()
        for pack in [data] if show is not None else data["benchmarks"]:
            state = "" if pack["available"] else " · preview only"
            view.line(
                (pack["id"], ACCENT),
                f"  [{pack['track']}] · {pack['targets']} targets · {pack['controls']} control{'s' if pack['controls'] != 1 else ''} · ",
                ", ".join(pack["evaluators"]),
                (state, MUTED),
            )
            view.line(pack["description"])
            if pack["requires"]:
                view.field("Requires", ", ".join(pack["requires"]))
            for row in pack.get("tasks", []):
                view.line(("\n" + row["id"], ACCENT), " · ", row["kind"])
                if vps := row.get("viewports"):
                    view.field("Viewports", ", ".join(f"{v['width']}×{v['height']}" for v in vps))
                view.line(row["prompt"], literal=True)
                for criterion in row.get("criteria", []):
                    view.line("  • ", criterion, literal=True)
                if "expect" in row:
                    view.field(
                        "Checks", json.dumps(row["expect"], ensure_ascii=False), literal=True
                    )
            view.console.print()
        if show is None:
            view.line("Inspect a pack with ", ("skillabl8 benchmarks --show writing", ACCENT))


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


def _build_agent(
    agent_kind: str,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
) -> Agent:
    clean = agent_kind.strip().lower()
    if clean == "codex":
        return Codex()
    return build_agent(clean, provider=provider, base_url=base_url, retries=retries)


def _check_run_credentials(
    agent_kind: str,
    models: list[str],
    *,
    provider: str | None = None,
    base_url: str | None = None,
    hint: str = "live trials or omit --run to plan locally",
) -> None:
    clean = agent_kind.strip().lower()
    if clean == "codex":
        if not os.getenv("CODEX_API_KEY", "").strip():
            raise ValueError(f"Set CODEX_API_KEY for {hint}")
        return
    if clean == "claude":
        if not os.getenv("ANTHROPIC_API_KEY", "").strip():
            raise ValueError("Set ANTHROPIC_API_KEY for isolated Claude Code execution")
        return
    if clean == "api":
        for m in models:
            providers.check_credentials(
                m, provider=provider, base_url=base_url, purpose="live trials"
            )
        return
    raise ValueError("Unknown --agent. Choose codex, claude or api.")


def _run(
    agent: Agent,
    plan: Experiment,
    data_dir: Path,
    as_json: bool,
    dry_run: bool = False,
    *,
    html: Path | None = None,
    retries: int = 0,
    max_tokens: int | None = None,
    existing: dict[TrialKey, Trial] | None = None,
    sandbox: SandboxMode = "off",
) -> None:
    store = Store(data_dir)
    if store.root.is_relative_to(plan.skill.path):
        raise ValueError("Run storage must be outside the source skill")
    asyncio.run(preflight(agent, plan.skill, plan.suite, sandbox=sandbox))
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
        if gen := plan.suite.generation:
            info["generation"] = gen.model_dump(mode="json")
            info["generator_overlaps"] = [m for m in plan.models if gen.overlaps(m)]
        if shared := benchmark_info(plan.suite):
            info["benchmark"] = shared.model_dump()
        if (authors := frozen_info(plan.suite)) and plan.suite.author:
            info["author_evals"] = authors.model_dump()
            info["author_generator_overlaps"] = [
                m for m in plan.models if plan.suite.author.overlaps(m)
            ]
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
            asyncio.run(
                execute(
                    agent,
                    plan,
                    record,
                    retries=retries,
                    max_tokens=max_tokens,
                    existing=existing,
                    sandbox=sandbox,
                )
            )
        except ExceptionGroup as exc:
            raise RuntimeError(f"Run interrupted: {exc.exceptions[0]}") from exc
    _display(store.report(plan.id), as_json, html=html)


Models = Annotated[
    list[str] | None,
    typer.Option("--model", "-m", metavar="ID", help="Model to test. Repeat for more."),
]
AgentOption = Annotated[
    str,
    typer.Option("--agent", metavar="KIND", help="Isolated runner: codex, claude or api."),
]
ProviderOption = Annotated[
    str | None,
    typer.Option(
        "--provider",
        metavar="VENDOR",
        help="Model API vendor: openai, anthropic, gemini or openai-compat.",
    ),
]
BaseUrlOption = Annotated[
    str | None,
    typer.Option(
        "--base-url",
        metavar="URL",
        help="HTTPS (or loopback) base URL for openai-compat provider.",
    ),
]
RetriesOption = Annotated[
    int,
    typer.Option(
        "--retries", min=0, max=5, metavar="N", help="Retries on transient 429/5xx/timeouts."
    ),
]
MaxTokensOption = Annotated[
    int | None,
    typer.Option(
        "--max-tokens",
        min=1,
        metavar="N",
        help="Stop launching new pairs once tokens spent reach N.",
    ),
]
AllowExternalOption = Annotated[
    bool,
    typer.Option(
        "--allow-external",
        help="Opt in to run a skill with detected external/tool dependencies on a reviewed suite.",
    ),
]
SandboxOption = Annotated[
    str,
    typer.Option(
        "--sandbox",
        metavar="MODE",
        help="Layer 2 command sandbox: off (default), docker or local.",
    ),
]


def _parse_sandbox(mode: str) -> SandboxMode:
    clean = mode.strip().lower()
    if clean not in ("off", "docker", "local"):
        raise ValueError("Invalid --sandbox mode. Choose off, docker or local.")
    return clean  # type: ignore[return-value]


Run = Annotated[bool, typer.Option("--run", help="Allow paid trials on trusted inputs.")]
AuthorEvals = Annotated[
    bool,
    typer.Option(
        "--author-evals",
        help="Select authors' evals.json cases. Combine with --suite to compare sources.",
    ),
]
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
    agent_kind: str = "codex",
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    max_tokens: int | None = None,
    sandbox: SandboxMode = "off",
) -> None:
    if report.mode != "plan" and report.trials_per_model:
        if report.mode == "run":
            if report.planned_trials and report.planned_trials > max_trials:
                raise ValueError(
                    f"Planned {report.planned_trials} trials exceed --max-trials {max_trials}. "
                    "Reduce the scope or explicitly raise the limit."
                )
            _check_run_credentials(agent_kind, report.models, provider=provider, base_url=base_url)
        asyncio.run(
            run_audit(
                report,
                candidates,
                _build_agent(agent_kind, provider=provider, base_url=base_url, retries=retries),
                Store(data_dir),
                jobs=jobs,
                trial_timeout=timeout,
                retries=retries,
                max_tokens=max_tokens,
                sandbox=sandbox,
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
    "generate", cls=Command, short_help="Build a frozen suite (local or two-stage blind universal)."
)
def generate_command(
    source: Annotated[
        str,
        typer.Argument(
            metavar="SOURCE",
            help="Skill name, directory, SKILL.md or github:owner/repo[/path][@ref].",
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            metavar="FILE",
            help="Save a new private JSON suite outside the skill.",
        ),
    ] = None,
    profile: Annotated[
        str | None,
        typer.Option(
            "--profile",
            metavar="ID",
            help="Select one ability (csv, property, test_design, review, refactor, or universal).",
        ),
    ] = None,
    universal: Annotated[
        bool,
        typer.Option(
            "--universal",
            help="Two-stage blind synthesis for any skill (Stage 1 strips solution, Stage 2 synthesizes blind tasks).",
        ),
    ] = False,
    modality: Annotated[
        str,
        typer.Option(
            "--modality",
            metavar="MODE",
            help="Modality for --universal synthesis: auto, text or visual.",
        ),
    ] = "auto",
    brief: Annotated[
        Path | None,
        typer.Option(
            "--brief",
            metavar="FILE",
            help="Use a reviewed Stage 1 CapabilityBrief JSON file for --universal synthesis.",
        ),
    ] = None,
    save_brief: Annotated[
        Path | None,
        typer.Option(
            "--save-brief",
            metavar="FILE",
            help="Save the sanitized Stage 1 CapabilityBrief JSON outside the skill.",
        ),
    ] = None,
    extract_model: Annotated[
        str | None,
        typer.Option(
            "--extract-model",
            metavar="MODEL",
            help="Optional Stage 1 LLM abstractor (defaults to offline local stripping).",
        ),
    ] = None,
    cases: Annotated[
        int | None, typer.Option(min=3, max=50, help="Total tasks including two controls.")
    ] = None,
    seed: Annotated[
        int | None,
        typer.Option(
            min=0, max=2**31 - 1, help="Local variation seed. Defaults to a fresh random seed."
        ),
    ] = None,
    generator: Annotated[
        str | None,
        typer.Option(metavar="MODEL", help="Plan model-assisted or universal synthesis."),
    ] = None,
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    retries: RetriesOption = 0,
    allow_external: AllowExternalOption = False,
    run: Annotated[
        bool, typer.Option("--run", help="Allow paid model synthesis request(s).")
    ] = False,
    timeout: Annotated[
        int, typer.Option(min=1, max=600, help="Generator request timeout in seconds.")
    ] = 90,
    as_json: JsonFlag = False,
) -> None:
    """Preview offline or freeze with -o. Universal mode synthesizes blind suites for any skill."""
    from .generation import generate_suite
    from .synthesize import synthesize_universal

    with _errors():
        use_universal = universal or profile == "universal"
        if not use_universal and (
            modality != "auto"
            or brief is not None
            or save_brief is not None
            or extract_model is not None
        ):
            raise ValueError(
                "--modality, --brief, --save-brief, and --extract-model require --universal."
            )
        if modality not in ("auto", "text", "visual"):
            raise ValueError("Invalid --modality. Choose auto, text or visual.")
        selection = (
            candidate_skill(source)
            if source.startswith("github:")
            else nullcontext(resolve_skill(source, default_roots()))
        )
        with selection as skill:
            actual_seed = secrets.randbelow(2**31) if seed is None else seed
            if use_universal:
                summary = synthesize_universal(
                    skill,
                    output=output,
                    cases=cases,
                    seed=actual_seed,
                    generator=generator,
                    run=run,
                    timeout=timeout,
                    modality=modality,  # type: ignore[arg-type]
                    brief_path=brief,
                    save_brief_path=save_brief,
                    extract_model=extract_model,
                    provider=provider,
                    base_url=base_url,
                    retries=retries,
                    allow_external=allow_external,
                )
            else:
                summary = generate_suite(
                    skill,
                    profile=profile,
                    output=output,
                    cases=cases,
                    seed=actual_seed,
                    generator=generator,
                    run=run,
                    timeout=timeout,
                    provider=provider,
                    base_url=base_url,
                    retries=retries,
                    allow_external=allow_external,
                )
        if as_json:
            typer.echo(json.dumps(summary, ensure_ascii=False))
        else:
            Terminal().generation(summary)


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
    author_evals: AuthorEvals = False,
    benchmark: BenchmarkOption = None,
    track: TrackOption = None,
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
    max_tokens: MaxTokensOption = None,
    retries: RetriesOption = 0,
    agent: AgentOption = "codex",
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    allow_external: AllowExternalOption = False,
    sandbox: SandboxOption = "off",
    jobs: Jobs = 1,
    timeout: Timeout = 180,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Plan a trial without installation. GitHub sources download an archive. Only --run calls a model."""
    with _errors():
        sb_mode = _parse_sandbox(sandbox)
        models = model or []
        _validate_mode(models, run, dry_run, output)
        tasks = load_suite(suite.expanduser()) if suite else None
        with candidate_skill(source) as skill:
            if sha256 is not None and skill.sha256 != sha256.lower():
                raise ValueError("Skill hash mismatch. Review the candidate again.")
            ref = source if source.startswith("github:") else None
            candidate = prepare_try(
                skill,
                tasks,
                ref,
                suite_path=suite,
                author_evals=author_evals,
                benchmarks=benchmark,
                allow_external=allow_external,
            )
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
                agent_kind=agent,
                provider=provider,
                base_url=base_url,
                retries=retries,
                max_tokens=max_tokens,
                sandbox=sb_mode,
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
    author_evals: AuthorEvals = False,
    benchmark: BenchmarkOption = None,
    track: TrackOption = None,
    suite: Annotated[
        Path | None,
        typer.Option(
            "--suite",
            "-s",
            metavar="FILE",
            help="Use a reviewed suite for one explicit skill directory.",
        ),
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
    max_tokens: MaxTokensOption = None,
    retries: RetriesOption = 0,
    agent: AgentOption = "codex",
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    allow_external: AllowExternalOption = False,
    sandbox: SandboxOption = "off",
    jobs: Jobs = 1,
    timeout: Timeout = 180,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Plan a skill audit locally. Paid runs require --run and explicit directories or --plan."""
    with _errors():
        sb_mode = _parse_sandbox(sandbox)
        selected_track = _parse_track(track)
        if plan and roots:
            raise ValueError("Choose directories or --plan")
        if selected_track is not None and (plan or suite):
            raise ValueError("Use --track when scanning directories, not with --plan or --suite.")
        models = model or []
        upgrade = from_model is not None or to_model is not None
        if upgrade:
            if not from_model or not to_model or from_model == to_model or model:
                raise ValueError("Use --from and --to with two distinct model IDs, without --model")
            models = [from_model, to_model]
        _validate_mode(models, run, dry_run, output)
        if run and not (plan or roots):
            raise ValueError("--run requires explicit directories or --plan")
        if suite and not roots:
            raise ValueError("--suite requires one explicit skill directory.")
        candidates, warnings = prepare(
            roots or default_roots(),
            plan,
            suite,
            author_evals=author_evals,
            benchmarks=benchmark,
            allow_external=allow_external,
            track=selected_track,
        )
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
            agent_kind=agent,
            provider=provider,
            base_url=base_url,
            retries=retries,
            max_tokens=max_tokens,
            sandbox=sb_mode,
        )


@app.command("eval", cls=Command, short_help="Run paired agent trials on one or more models.")
def evaluate(
    skill: Annotated[
        str | None, typer.Argument(metavar="SKILL", help="Skill name, directory or SKILL.md.")
    ] = None,
    suite: Annotated[
        Path | None, typer.Option("--suite", "-s", metavar="FILE", help="YAML or JSON task suite.")
    ] = None,
    model: Annotated[
        list[str] | None,
        typer.Option("--model", "-m", metavar="ID", help="Model ID. Repeat for more models."),
    ] = None,
    resume: Annotated[
        str | None,
        typer.Option(
            "--resume", metavar="RUN_ID", help="Resume an incomplete run, reusing valid trials."
        ),
    ] = None,
    runs: Annotated[int, typer.Option(min=1, metavar="N", help="Repeats per task and model.")] = 1,
    jobs: Annotated[int, typer.Option(min=1, metavar="N", help="Concurrent pairs.")] = 1,
    timeout: Annotated[
        int, typer.Option(min=1, metavar="SEC", help="Seconds per agent execution.")
    ] = 180,
    retries: RetriesOption = 0,
    max_tokens: MaxTokensOption = None,
    agent: AgentOption = "codex",
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    allow_external: AllowExternalOption = False,
    sandbox: SandboxOption = "off",
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Verify isolation without calling a model.")
    ] = False,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Run paired trials. Live runs use credentials and may incur charges."""
    with _errors():
        sb_mode = _parse_sandbox(sandbox)
        existing: dict[TrialKey, Trial] | None = None
        if resume is not None:
            if skill is not None or suite is not None or model is not None:
                raise ValueError("Use --resume RUN_ID alone without SKILL, --suite or --model.")
            prev, existing = Store(data_dir).load_for_resume(resume)
            runner_kind = agent if agent != "codex" else prev.agent
            runner = _build_agent(
                runner_kind, provider=provider, base_url=base_url, retries=retries
            )
            plan = Experiment(
                **prev.model_dump(
                    exclude={
                        "id",
                        "created",
                        "resumed_from",
                        "agent",
                        "agent_version",
                        "jobs",
                        "timeout",
                    }
                ),
                resumed_from=prev.id,
                agent=runner.name,
                agent_version=runner.version,
                jobs=jobs,
                timeout=timeout,
            )
            if not dry_run:
                _check_run_credentials(
                    runner_kind,
                    plan.models,
                    provider=provider,
                    base_url=base_url,
                    hint="live trials, or use --dry-run for a free preflight",
                )
            _run(
                runner,
                plan,
                data_dir,
                as_json,
                dry_run,
                retries=retries,
                max_tokens=max_tokens,
                existing=existing,
                sandbox=sb_mode,
            )
            return
        if skill is None or suite is None or not model:
            raise ValueError(
                "Provide SKILL, --suite FILE and at least one --model ID (or --resume RUN_ID)."
            )
        tasks = load_suite(suite.expanduser())
        selected = resolve_skill(skill, default_roots())
        validate_benchmark(selected, tasks, allow_external=allow_external)
        check_suite_location(selected, tasks, suite)
        evidence = classify_tasks(
            selected, tasks, author_inputs=None if tasks.author else inspect_author(selected).tasks
        )
        runner = _build_agent(agent, provider=provider, base_url=base_url, retries=retries)
        plan = Experiment(
            skill=selected,
            track=classify_tracks(selected)[0],
            suite=tasks,
            suite_source=("mixed" if any(t.kind != "author" for t in tasks.tasks) else "author")
            if tasks.author
            else (
                "generated"
                if tasks.generation
                else "benchmark"
                if tasks.benchmark
                else "external"
                if tasks.external
                else "manual"
            ),
            task_evidence=evidence,
            agent=runner.name,
            agent_version=runner.version,
            models=model,
            runs=runs,
            timeout=timeout,
            jobs=jobs,
        )
        if not dry_run:
            _check_run_credentials(
                agent,
                plan.models,
                provider=provider,
                base_url=base_url,
                hint="live trials, or use --dry-run for a free preflight",
            )
        _run(
            runner,
            plan,
            data_dir,
            as_json,
            dry_run,
            retries=retries,
            max_tokens=max_tokens,
            sandbox=sb_mode,
        )


@app.command(
    "compare", cls=Command, short_help="Compare skill versions (v1 -> v2) live or offline."
)
def compare_command(
    v1: Annotated[
        str | None,
        typer.Argument(metavar="V1", help="Baseline skill version (dir, SKILL.md or github:...)."),
    ] = None,
    v2: Annotated[
        str | None,
        typer.Argument(metavar="V2", help="Updated skill version (dir, SKILL.md or github:...)."),
    ] = None,
    from_run: Annotated[
        str | None,
        typer.Option("--from-run", metavar="RUN_ID", help="Saved v1 run ID for offline diffing."),
    ] = None,
    to_run: Annotated[
        str | None,
        typer.Option("--to-run", metavar="RUN_ID", help="Saved v2 run ID for offline diffing."),
    ] = None,
    review_v1: Annotated[
        Path | None,
        typer.Option(
            "--review-v1", metavar="FILE", help="Completed blind review sheet for v1 run."
        ),
    ] = None,
    review_v2: Annotated[
        Path | None,
        typer.Option(
            "--review-v2", metavar="FILE", help="Completed blind review sheet for v2 run."
        ),
    ] = None,
    judge_v1: Annotated[
        Path | None,
        typer.Option("--judge-v1", metavar="FILE", help="Completed LLM judge file for v1 run."),
    ] = None,
    judge_v2: Annotated[
        Path | None,
        typer.Option("--judge-v2", metavar="FILE", help="Completed LLM judge file for v2 run."),
    ] = None,
    suite: Annotated[
        Path | None,
        typer.Option(
            "--suite", "-s", metavar="FILE", help="Shared task suite for live comparison."
        ),
    ] = None,
    benchmark: BenchmarkOption = None,
    model: Models = None,
    run: Run = False,
    dry_run: DryRun = False,
    details: Details = False,
    runs: Runs = 1,
    max_trials: MaxTrials = 150,
    max_tokens: MaxTokensOption = None,
    retries: RetriesOption = 0,
    agent: AgentOption = "codex",
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    allow_external: AllowExternalOption = False,
    sandbox: SandboxOption = "off",
    jobs: Jobs = 1,
    timeout: Timeout = 180,
    html: HtmlPath = None,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Compare v1 -> v2 on the same suite (live 3-arm shared baseline, or offline --from-run/--to-run)."""
    with _errors():
        sb_mode = _parse_sandbox(sandbox)
        offline = from_run is not None or to_run is not None
        if offline:
            if not from_run or not to_run:
                raise ValueError("Offline comparison requires both --from-run and --to-run.")
            if v1 is not None or v2 is not None or run or dry_run or suite or benchmark:
                raise ValueError(
                    "Use --from-run/--to-run separately from live V1 V2 skill arguments."
                )
            result = compare_runs(
                Store(data_dir),
                from_run,
                to_run,
                models=model or None,
                review_v1=review_v1,
                review_v2=review_v2,
                judge_v1=judge_v1,
                judge_v2=judge_v2,
            )
            exported = export_compare_html(result, html) if html is not None else None
            if as_json:
                typer.echo(result.model_dump_json())
            else:
                view = Terminal()
                view.skill_comparison(result, details=details)
                if exported:
                    view.field("HTML", (view.path(exported), ACCENT), literal=True)
            if result.status != "complete":
                raise typer.Exit(1)
            return

        if v1 is None or v2 is None:
            raise ValueError(
                "Provide V1 and V2 skill paths, or use --from-run RUN_V1 --to-run RUN_V2 offline."
            )
        if any(x is not None for x in (review_v1, review_v2, judge_v1, judge_v2)):
            raise ValueError(
                "--review-v1/v2 and --judge-v1/v2 apply only with --from-run/--to-run."
            )
        models = model or []
        _validate_mode(models, run, dry_run, None)
        loaded_suite = load_suite(suite.expanduser()) if suite else None
        sel1 = (
            candidate_skill(v1)
            if v1.startswith("github:")
            else nullcontext(resolve_skill(v1, default_roots()))
        )
        sel2 = (
            candidate_skill(v2)
            if v2.startswith("github:")
            else nullcontext(resolve_skill(v2, default_roots()))
        )
        with sel1 as skill_v1, sel2 as skill_v2:
            resolved_suite, warnings = resolve_compare_suite(
                skill_v1,
                skill_v2,
                suite=loaded_suite,
                suite_path=suite,
                benchmarks=benchmark,
                allow_external=allow_external,
            )
            per_model = len(resolved_suite.tasks) * runs * 3
            planned_trials = per_model * len(models) if models else None
            if not run and not dry_run:
                info = {
                    "mode": "plan",
                    "v1_skill": skill_v1.name,
                    "v2_skill": skill_v2.name,
                    "v1_sha256": skill_v1.sha256,
                    "v2_sha256": skill_v2.sha256,
                    "suite_sha256": resolved_suite.sha256,
                    "tasks": len(resolved_suite.tasks),
                    "models": models,
                    "runs": runs,
                    "trials_per_model": per_model,
                    "planned_trials": planned_trials,
                    "warnings": warnings,
                    "dry_run": False,
                }
                if as_json:
                    typer.echo(json.dumps(info))
                else:
                    Terminal().compare_plan(info)
                return

            runner = _build_agent(agent, provider=provider, base_url=base_url, retries=retries)
            if dry_run:
                asyncio.run(
                    preflight_compare(runner, skill_v1, skill_v2, resolved_suite, sandbox=sb_mode)
                )
                info = {
                    "mode": "dry_run",
                    "agent": runner.name,
                    "agent_version": runner.version,
                    "v1_skill": skill_v1.name,
                    "v2_skill": skill_v2.name,
                    "v1_sha256": skill_v1.sha256,
                    "v2_sha256": skill_v2.sha256,
                    "suite_sha256": resolved_suite.sha256,
                    "tasks": len(resolved_suite.tasks),
                    "models": models,
                    "runs": runs,
                    "trials_per_model": per_model,
                    "planned_trials": planned_trials,
                    "warnings": warnings,
                    "dry_run": True,
                }
                if as_json:
                    typer.echo(json.dumps(info))
                else:
                    Terminal().compare_plan(info)
                return

            assert planned_trials is not None
            if planned_trials > max_trials:
                raise ValueError(
                    f"Planned {planned_trials} trials exceed --max-trials {max_trials}. "
                    "Reduce scope or explicitly raise --max-trials."
                )
            _check_run_credentials(
                agent,
                models,
                provider=provider,
                base_url=base_url,
                hint="live comparison trials, or omit --run to plan locally",
            )
            p1, p2, _ = prepare_compare_plans(
                skill_v1,
                skill_v2,
                suite=resolved_suite,
                suite_path=suite,
                models=models,
                agent_name=runner.name,
                agent_version=runner.version,
                runs=runs,
                timeout=timeout,
                jobs=jobs,
                allow_external=allow_external,
            )
            store = Store(data_dir)
            asyncio.run(
                preflight_compare(runner, skill_v1, skill_v2, resolved_suite, sandbox=sb_mode)
            )
            asyncio.run(
                execute_compare(
                    runner,
                    p1,
                    p2,
                    store,
                    retries=retries,
                    max_tokens=max_tokens,
                    sandbox=sb_mode,
                    progress=None if as_json else Terminal(stderr=True).line,
                )
            )
            result = compare_runs(store, p1.id, p2.id)
            exported = export_compare_html(result, html) if html is not None else None
            if as_json:
                typer.echo(result.model_dump_json())
            else:
                view = Terminal()
                view.skill_comparison(result, details=details)
                if exported:
                    view.field("HTML", (view.path(exported), ACCENT), literal=True)
            if result.status != "complete":
                raise typer.Exit(1)


@app.command(cls=Command, short_help="Try a sample offline. No API key needed.")
def demo(
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
    compare: Annotated[
        bool, typer.Option("--compare", help="Compare three simulated models.")
    ] = False,
    workbench: Annotated[
        bool,
        typer.Option(
            "--workbench",
            help="Populate all 6 evaluation tracks plus a v1 -> v2 pair for the Web workbench.",
        ),
    ] = False,
    html: HtmlPath = None,
) -> None:
    """Exercise the full scoring and storage flow with offline synthetic responses."""
    with _errors():
        if compare and workbench:
            raise ValueError("Use --compare and --workbench separately.")
        if workbench:
            store = Store(data_dir)
            created = populate_workbench_demo(store)
            exported = export_workbench_html(store, html) if html is not None else None
            payload = {
                "agent": "demo",
                "mode": "workbench",
                "tracks": 6,
                "runs": created,
                "html": str(exported) if exported else None,
            }
            if as_json:
                typer.echo(json.dumps(payload))
            else:
                view = Terminal()
                view.header("Demo Workbench", Text("6 TRACKS", style=ACCENT))
                view.field("Recorded", f"{len(created)} simulated runs across all 6 tracks")
                if exported:
                    view.field("HTML", (view.path(exported), ACCENT), literal=True)
                view.line(
                    ("Next  ", MUTED),
                    "Run ",
                    ("skillabl8 ui", ACCENT),
                    " or ",
                    ("skillabl8 ui --export site.html", ACCENT),
                )
            return
        if compare:
            simulated, experiment = comparison()
            _run(simulated, experiment, data_dir, as_json, html=html)
            return
        agent = Demo()
        plan = Experiment(
            skill=resolve_skill(str(EXAMPLE / "ticket-code"), []),
            track="meta",
            suite=load_suite(EXAMPLE / "suite.yaml"),
            agent=agent.name,
            agent_version=agent.version,
            models=["fixture"],
            runs=1,
            timeout=10,
            jobs=1,
        )
        _run(agent, plan, data_dir, as_json, html=html)


@app.command(cls=Command, short_help="Preview or run a blind LLM judge on open-ended cases.")
def judge(
    run_id: Annotated[str, typer.Argument(metavar="RUN_ID", help="Completed experiment.")],
    model: Annotated[
        str,
        typer.Option(
            "--model",
            "-m",
            help="Judge model ID (e.g. gpt-5.4, anthropic:claude-sonnet-4-5, gemini:gemini-2.5-pro).",
        ),
    ],
    run: Annotated[
        bool,
        typer.Option("--run", help="Send private case data and answers to the provider. Paid."),
    ] = False,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", metavar="FILE", help="New private judge file.")
    ] = None,
    resume: Annotated[
        Path | None, typer.Option("--resume", metavar="FILE", help="Reuse a verified partial file.")
    ] = None,
    provider: ProviderOption = None,
    base_url: BaseUrlOption = None,
    retries: RetriesOption = 0,
    max_calls: Annotated[
        int, typer.Option("--max-calls", min=1, help="Maximum requests for this invocation.")
    ] = 100,
    timeout: Annotated[
        int, typer.Option("--timeout", min=1, max=600, help="Seconds per request.")
    ] = 90,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Preview two calls per open-ended pair. Use --run -o FILE to authorize."""
    with _errors():
        batch = Store(data_dir).judge(run_id)
        console = Terminal(stderr=True).console
        live = run and not as_json and console.is_interactive
        with console.status("Checking judge inputs") if live else nullcontext() as spinner:

            def progress(i: int, n: int) -> None:
                if spinner:
                    spinner.update(f"LLM Judge · {model} · Request {i}/{n}")

            result = batch.run(
                model,
                run=run,
                output=output,
                resume=resume,
                max_calls=max_calls,
                timeout=timeout,
                progress=progress,
                provider=provider,
                base_url=base_url,
                retries=retries,
            )
        if as_json:
            typer.echo(result.model_dump_json())
        else:
            view = Terminal()
            view.header("Blind grading")
            view.judge_summary(result)
            if output:
                view.field("Private", str(output), literal=True)
                replay = ["skillabl8", "report", run_id, "--judge-in", str(output)]
                if data_dir != DEFAULT_DIR:
                    replay.extend(["--data-dir", str(data_dir)])
                view.field("Replay", shlex.join(replay), literal=True)
        if result.status == "partial":
            raise typer.Exit(1)


@app.command(cls=Command, short_help="Check the evidence and inspect results by task.")
def report(
    run_id: Annotated[
        str | None, typer.Argument(metavar="RUN_ID", help="Defaults to the most recent run.")
    ] = None,
    details: Annotated[bool, typer.Option("--details", help="Show pass counts per task.")] = False,
    review_out: Annotated[
        Path | None,
        typer.Option(
            "--review-out",
            metavar="FILE",
            help="Write a private blind review sheet for open-ended cases.",
        ),
    ] = None,
    review_in: Annotated[
        Path | None,
        typer.Option(
            "--review-in",
            metavar="FILE",
            help="Apply a completed blind review to this report only.",
        ),
    ] = None,
    judge_in: Annotated[
        Path | None,
        typer.Option("--judge-in", metavar="FILE", help="Replay private judge results offline."),
    ] = None,
    html: HtmlPath = None,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Verify recorded evidence and recompute a saved report."""
    with _errors():
        if review_out and html:
            html_dest = html.expanduser().resolve()
            if html_dest in (
                review_out.expanduser().resolve(),
                visual_review_path(review_out).expanduser().resolve(),
            ):
                raise ValueError("Use separate files for private review and HTML.")
        result = Store(data_dir).report(
            run_id, review_out=review_out, review_in=review_in, judge_in=judge_in
        )
        _display(result, as_json, details, html)
        if review_out and not as_json:
            view = Terminal()
            view.field(
                "Private", str(review_out), " · Fill A/B passed fields, then use --review-in FILE."
            )
            gallery = visual_review_path(review_out)
            has_visual = bool(
                (result.benchmark and result.benchmark.visual)
                or (
                    result.generation
                    and any(r.modality == "visual" for r in result.generation.rubrics.values())
                )
            )
            if has_visual and gallery.is_file():
                view.field("Visual", str(gallery), literal=True)


@app.command(
    "import", cls=Command, short_help="Import SkillsBench, Tessl or JSONL datasets offline."
)
def import_command(
    source: Annotated[
        Path,
        typer.Argument(metavar="SOURCE", help="Dataset file or directory to import."),
    ],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", metavar="FILE", help="Save frozen private JSON suite."),
    ] = None,
    fmt: Annotated[
        str,
        typer.Option(
            "--format", "-f", metavar="FMT", help="Format: auto, skillsbench, tessl or jsonl."
        ),
    ] = "auto",
    name: Annotated[
        str | None,
        typer.Option("--name", metavar="LABEL", help="Optional public dataset label."),
    ] = None,
    modality: Annotated[
        str,
        typer.Option(
            "--modality", metavar="MODE", help="Default qualitative modality: auto, text or visual."
        ),
    ] = "auto",
    limit: Annotated[
        int | None,
        typer.Option("--limit", min=1, max=100, metavar="N", help="Maximum tasks to import."),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """Convert third-party skill eval datasets into cryptographically frozen SkillAbl8 suites."""
    with _errors():
        if fmt not in ("auto", "skillsbench", "tessl", "jsonl"):
            raise ValueError("Invalid --format. Choose auto, skillsbench, tessl or jsonl.")
        if modality not in ("auto", "text", "visual"):
            raise ValueError("Invalid --modality. Choose auto, text or visual.")
        _, summary = import_suite(
            source,
            fmt=fmt,  # type: ignore[arg-type]
            name=name,
            modality=modality,  # type: ignore[arg-type]
            limit=limit,
            output=output,
        )
        if as_json:
            typer.echo(json.dumps(summary, ensure_ascii=False))
            return
        view = Terminal()
        view.header("Import", Text(summary["mode"].upper(), style=ACCENT))
        view.field("Dataset", (summary["source_name"], "bold"), "  ·  ", summary["format"])
        view.field(
            "Tasks",
            f"{summary['tasks']} total ({summary['targets']} targets, {summary['controls']} controls)",
        )
        view.field("Evaluators", ", ".join(summary["evaluators"]))
        if summary["skipped"]:
            view.field("Skipped", str(summary["skipped"]))
        view.field("SHA-256", summary["suite_sha256"], literal=True)
        if summary["output"]:
            view.field("Saved", view.path(Path(summary["output"])), literal=True)
        else:
            view.line(("Preview only. ", MUTED), "Add -o FILE to freeze this dataset as a suite.")


@app.command("sandbox", cls=Command, short_help="Check Layer 2 Docker and local sandbox readiness.")
def sandbox_command(as_json: JsonFlag = False) -> None:
    """Inspect whether hardened Docker and local isolated sandboxes are available."""
    with _errors():
        info = sandbox_status()
        if as_json:
            typer.echo(json.dumps(info))
            return
        view = Terminal()
        view.header("Sandbox")
        docker_text = (
            f"ready (v{info['docker_version']})"
            if info["docker_available"]
            else ("installed, daemon stopped" if info["docker_installed"] else "not installed")
        )
        view.field("Docker", docker_text)
        view.field("Local", "ready (sanitized env, temp workspace)")
        view.field("Default", str(info["default_image"]))
        view.line(
            ("Usage  ", MUTED),
            "Pass --sandbox docker (recommended) or --sandbox local to eval / audit / compare.",
        )


@app.command(
    "ui", cls=Command, short_help="Launch local/LAN Web workbench or export static matrix site."
)
def ui_command(
    export: Annotated[
        Path | None,
        typer.Option(
            "--export",
            "-o",
            metavar="FILE",
            help="Export a standalone privacy-safe static HTML matrix site without starting a server.",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option(
            "--host",
            metavar="ADDR",
            help="Bind address (loopback by default, or 0.0.0.0 when --lan is enabled).",
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", min=0, max=65535, metavar="PORT", help="Port for local server."),
    ] = 8765,
    lan: Annotated[
        bool,
        typer.Option(
            "--lan",
            help="Expose read-only dashboard on your LAN and protect checks/blind review with a one-time operator token.",
        ),
    ] = False,
    token: Annotated[
        str | None,
        typer.Option(
            "--token",
            metavar="TOKEN",
            help="Custom operator token for --lan mode (auto-generated if omitted).",
        ),
    ] = None,
    limit: Annotated[
        int,
        typer.Option("--limit", min=1, max=1000, metavar="N", help="Maximum runs to aggregate."),
    ] = 200,
    no_open: Annotated[
        bool,
        typer.Option("--no-open", help="Do not automatically open the browser tab."),
    ] = False,
    data_dir: DataDir = DEFAULT_DIR,
    as_json: JsonFlag = False,
) -> None:
    """Open the Web evaluation workbench (loopback or LAN safe mode) or export a static site."""
    with _errors():
        store = Store(data_dir)
        if export is not None:
            dest = export_workbench_html(store, export, limit=limit)
            snap = build_snapshot(store, limit=limit, include_environment=False)
            payload = {"mode": "exported", "output": str(dest), "kpis": snap["kpis"]}
            if as_json:
                typer.echo(json.dumps(payload))
            else:
                view = Terminal()
                view.header("Workbench", Text("EXPORTED", style=ACCENT))
                kpis = snap["kpis"]
                assert isinstance(kpis, dict)
                view.field(
                    "Matrix",
                    f"{kpis['skills_count']} skills × {kpis['models_count']} models ({kpis['total_runs']} runs)",
                )
                view.field("HTML", (view.path(dest), ACCENT), literal=True)
            return

        if token and not lan:
            raise ValueError("--token requires --lan.")
        server = create_workbench_server(store, host=host, port=port, lan=lan, operator_token=token)
        actual_port = server.server_address[1]
        local_url = f"http://127.0.0.1:{actual_port}" if lan else f"http://{host}:{actual_port}"
        view = Terminal()
        badge = Text("LAN SAFE", style=ACCENT) if lan else Text("LIVE", style=ACCENT)
        view.header("Workbench", badge)
        view.field("Local", (local_url, ACCENT), literal=True)
        if lan:
            lan_ip = detect_lan_ip()
            if lan_ip:
                view.field("LAN", (f"http://{lan_ip}:{actual_port}", ACCENT), literal=True)
            else:
                view.field(
                    "Bind",
                    (f"http://{server.server_address[0]}:{actual_port}", ACCENT),
                    literal=True,
                )
            assert server.operator_token is not None
            view.field("Token", server.operator_token, literal=True)
            view.line(
                ("Security  ", MUTED),
                "LAN viewers see read-only aggregates only. Use Token in UI to unlock checks, blind review, and judge.",
            )
        else:
            view.line(("Press Ctrl+C to stop. ", MUTED), "Bound to loopback only.")
        view.field("Data", view.path(store.root), literal=True)
        if not no_open:
            webbrowser.open(local_url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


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
