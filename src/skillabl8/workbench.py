"""Local & LAN-safe Web evaluation workbench server and privacy-safe static matrix exporter."""

from __future__ import annotations

import asyncio
import base64
import inspect
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, cast
from urllib.parse import parse_qs, urlparse

from . import author, benchmarks, sandbox, synthesize, visual
from .agent import Agent
from .agents import build_agent
from .author_review import blind_form, render_visual_pairs
from .capabilities import TRACKS, TrackId, classify, classify_tracks, track_catalog
from .compare import compare_runs
from .config import WorkbenchConfig, load_config, save_config
from .decisions import decide
from .engine import Experiment, execute
from .evidence import classify_tasks
from .generate import generate
from .policy import implicit_issue
from .skills import Skill, default_roots, resolve_skill, scan
from .store import Report, Store

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_REVIEW_FILENAME = "workbench_review.json"
_JUDGE_FILENAME = "judge.json"
_MAX_POST_BYTES = 2 * 1024 * 1024
_MAX_WEB_RUNS = 5
_MAX_WEB_MODELS = 4
_MAX_EVENTS = 120
_AGENTS = frozenset({"codex", "claude", "api"})
_CHECK_SOURCES = frozenset({"benchmark", "author", "universal"})
_MODALITIES = frozenset({"auto", "text", "visual"})
_PROVIDERS = frozenset({"", "openai", "anthropic", "gemini", "openai-compat"})
_PATH_RE = re.compile(r"(?:/[A-Za-z0-9._-]+){2,}|[A-Za-z]:\\(?:[^\\\s]+\\)+[^\\\s]*")


class WorkbenchServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying LAN mode and operator token metadata."""

    lan: bool = False
    operator_token: str | None = None


def _is_usable_lan_ip(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return False
    # Exclude RFC 2544 benchmark / proxy TUN ranges (198.18.0.0/15) and CGNAT (100.64.0.0/10).
    if addr in ipaddress.IPv4Network("198.18.0.0/15"):
        return False
    if addr in ipaddress.IPv4Network("100.64.0.0/10"):
        return False
    return addr.is_private


def detect_lan_ip() -> str | None:
    """Best-effort local LAN IPv4 lookup, skipping loopback and proxy TUN (198.18.0.0/15)."""
    # On macOS, query physical Wi-Fi / Ethernet interfaces first to bypass VPN/Clash TUN routes.
    if shutil.which("ipconfig"):
        for iface in ("en0", "en1", "en2", "en3"):
            try:
                proc = subprocess.run(
                    ["ipconfig", "getifaddr", iface],
                    capture_output=True,
                    text=True,
                    timeout=1,
                    check=False,
                )
                candidate = proc.stdout.strip()
                if candidate and _is_usable_lan_ip(candidate):
                    return candidate
            except OSError:
                break
    # Fallback: non-transmitting UDP route probe
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if isinstance(ip, str) and _is_usable_lan_ip(ip):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    # Last resort: host address list
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if _is_usable_lan_ip(ip):
                return ip
    except OSError:
        pass
    return None


def _saved_review_path(store: Store, run_id: str) -> Path | None:
    path = store.root / run_id / _REVIEW_FILENAME
    return path if path.is_file() else None


def _saved_judge_path(store: Store, run_id: str) -> Path | None:
    path = store.root / run_id / _JUDGE_FILENAME
    return path if path.is_file() else None


def _public_error(exc: BaseException, *, redact_paths: bool = True) -> str:
    text = str(exc).strip() or type(exc).__name__
    if redact_paths:
        text = _PATH_RE.sub("<path>", text)
    if len(text) > 320:
        return text[:317] + "..."
    return text


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%H:%M:%S")


def _load_public_judge(store: Store, run_id: str, path: Path) -> dict[str, object]:
    """Replay a judge file into aggregates. Quotes and answers stay on disk."""
    try:
        summary, _ = store.judge(run_id).replay(path)
    except ValueError:
        return {"status": "invalid"}
    return {
        "status": summary.status,
        "model": summary.model,
        "resolved_model": summary.resolved_model,
        "pairs": summary.pairs,
        "scored_pairs": summary.scored_pairs,
        "pending_pairs": summary.pending_pairs,
        "uncertain_pairs": summary.uncertain_pairs,
        "disagreements": summary.disagreements,
        "generator_overlap": summary.generator_overlap,
        "error": summary.error,
    }


def _report_with_grades(
    store: Store, run_id: str, review_path: Path | None, judge_path: Path | None
) -> tuple[Report, Path | None, dict[str, object] | None]:
    judge_public: dict[str, object] | None = (
        _load_public_judge(store, run_id, judge_path) if judge_path else None
    )
    judge_ok = judge_public is not None and judge_public.get("status") != "invalid"
    review_arg = review_path
    judge_arg = None if review_arg or not judge_ok else judge_path
    try:
        report = store.report(run_id, review_in=review_arg, judge_in=judge_arg)
    except ValueError:
        if review_arg is None and judge_arg is None:
            raise
        review_arg = None
        if judge_ok and judge_path is not None:
            try:
                report = store.report(run_id, judge_in=judge_path)
            except ValueError:
                report = store.report(run_id)
                judge_public = {"status": "invalid"}
        else:
            report = store.report(run_id)
            if judge_path is not None:
                judge_public = {"status": "invalid"}
    return report, review_arg, judge_public


def _compare_grades(store: Store, run_id: str) -> tuple[Path | None, Path | None]:
    review = _saved_review_path(store, run_id)
    if review is not None:
        return review, None
    return None, _saved_judge_path(store, run_id)


def _skill_roots(roots: list[Path] | None) -> list[Path]:
    return default_roots() if roots is None else roots


def _matched_pack_ids(skill: Skill) -> list[str]:
    try:
        tags = classify(skill)
    except ValueError:
        return []
    return benchmarks.suggest(tags)


def list_installed_skills(roots: list[Path] | None = None) -> dict[str, object]:
    """List local skills for the live check composer. Not included in static export."""
    found, warnings = scan(_skill_roots(roots))
    rows: list[dict[str, object]] = []
    for skill in found:
        try:
            primary, matched = classify_tracks(skill)
        except ValueError:
            primary, matched = "workflow", ["workflow"]
        draft = author.inspect_author(skill)
        matched_packs = _matched_pack_ids(skill)
        rows.append(
            {
                "name": skill.name,
                "description": skill.description[:240],
                "path": str(skill.path),
                "sha256": skill.sha256,
                "track": primary,
                "tracks": matched,
                "author_evals_count": len(draft.tasks),
                "matched_packs": matched_packs,
                "has_external_deps": bool(implicit_issue(skill)),
            }
        )
    return {"skills": rows, "warnings": warnings[:12]}


def _whole_number(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be a whole number.")
    return value


def _validate_source(source: str) -> str:
    clean = source.strip().lower() or "benchmark"
    if clean not in _CHECK_SOURCES:
        raise ValueError("Choose benchmark, author, or universal as the evaluation source.")
    return clean


def preview_check(
    ref: str,
    *,
    source: str = "benchmark",
    benchmark: str = "auto",
    models: list[str] | None = None,
    runs: int = 1,
    generator_model: str = "",
    universal_cases: int = 8,
    modality: str = "auto",
    allow_external: bool = False,
    roots: list[Path] | None = None,
) -> dict[str, object]:
    """Count trials for a benchmark, author eval, or universal blind synthesis plan (zero cost)."""
    if not isinstance(ref, str) or not ref.strip() or len(ref) > 500:
        raise ValueError("Choose an installed skill.")
    src = _validate_source(source)
    if (
        not isinstance(benchmark, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]+", benchmark)
        or len(benchmark) > 40
    ):
        raise ValueError("Unknown benchmark.")
    if runs < 1 or runs > _MAX_WEB_RUNS:
        raise ValueError(f"The workbench repeats each task at most {_MAX_WEB_RUNS} times.")
    if universal_cases < 5 or universal_cases > 22:
        raise ValueError("Universal synthesis requires between 5 and 22 cases.")
    mod = modality.strip().lower() or "auto"
    if mod not in _MODALITIES:
        raise ValueError("Modality must be auto, text, or visual.")
    names = Experiment.unique_models(list(models or []))
    if len(names) > _MAX_WEB_MODELS:
        raise ValueError(f"The workbench checks at most {_MAX_WEB_MODELS} models at once.")
    skill = resolve_skill(ref.strip(), _skill_roots(roots))
    return _preview_for_skill(
        skill,
        source=src,
        benchmark=benchmark,
        models=names,
        runs=runs,
        generator_model=generator_model.strip(),
        universal_cases=universal_cases,
        modality=cast(Literal["auto", "text", "visual"], mod),
        allow_external=allow_external,
    )


def _preview_for_skill(
    skill: Skill,
    *,
    source: str,
    benchmark: str,
    models: list[str],
    runs: int,
    generator_model: str,
    universal_cases: int,
    modality: Literal["auto", "text", "visual"],
    allow_external: bool,
) -> dict[str, object]:
    primary, matched = classify_tracks(skill)
    ext_issue = implicit_issue(skill)

    if source == "author":
        draft = author.inspect_author(skill)
        tasks = draft.tasks
        ready = bool(tasks) and bool(models)
        reason = (
            f"Uses {len(tasks)} author-supplied eval case{'s' if len(tasks) != 1 else ''} "
            "(strictly isolated from enabled workspaces)."
            if tasks
            else "No usable author evals.json found in this skill package."
        )
        if tasks and not models:
            reason = "Add at least one model. Nothing is sent until you confirm the trial count."
        elif tasks and ext_issue and not allow_external:
            ready = False
            reason = ext_issue
        manual = sum(t.expect.manual for t in tasks)
        trials = len(models) * len(tasks) * runs * 2 if models and tasks else 0
        return {
            "skill": skill.name,
            "sha256": skill.sha256,
            "track": primary,
            "tracks": matched,
            "source": "author",
            "suite_source": "author",
            "ready": ready,
            "reason": reason,
            "packs": [],
            "targets": len(tasks),
            "controls": 0,
            "manual": manual,
            "tasks": len(tasks),
            "models": models,
            "runs": runs,
            "trials": trials,
            "synthesis_calls": 0,
            "brief": None,
            "has_external_deps": bool(ext_issue),
            "formula": f"{len(models)} models × {len(tasks)} author cases × {runs} repeats × 2 arms",
        }

    if source == "universal":
        brief = synthesize.extract_brief_local(skill, modality=modality)
        controls = 2
        targets = universal_cases - controls
        trials = len(models) * universal_cases * runs * 2 if models else 0
        ready = bool(models) and bool(generator_model)
        reason = (
            f"Stage 1 stripped SKILL.md locally into a {brief.modality} brief ({brief.track}). "
            f"Stage 2 will synthesize {targets} targets + {controls} controls using {generator_model}, "
            "then run paired trials."
            if generator_model
            else "Choose a generator model to synthesize blind tasks from this CapabilityBrief."
        )
        if generator_model and not models:
            reason = "Add at least one target model to test."
        elif ext_issue and not allow_external:
            ready = False
            reason = ext_issue
        return {
            "skill": skill.name,
            "sha256": skill.sha256,
            "track": primary,
            "tracks": matched,
            "source": "universal",
            "suite_source": "generated",
            "ready": ready,
            "reason": reason,
            "packs": [],
            "targets": targets,
            "controls": controls,
            "manual": universal_cases,
            "tasks": universal_cases,
            "models": models,
            "runs": runs,
            "trials": trials,
            "synthesis_calls": 1,
            "brief": brief.model_dump(mode="json"),
            "has_external_deps": bool(ext_issue),
            "formula": (
                f"1 synthesis call + {len(models)} models × {universal_cases} blind tasks "
                f"× {runs} repeats × 2 arms"
            ),
        }

    # Default: shared benchmark pack
    tags = classify(skill)
    selection = ["auto"] if benchmark == "auto" else [benchmark]
    try:
        planned = benchmarks.plan_benchmarks(selection, tags, generate(skill))
    except ValueError as exc:
        raise ValueError(str(exc)) from None
    suite = planned.suite
    tasks = suite.tasks if suite is not None else []
    needs_sandbox = any(task.expect.command is not None for task in tasks)
    ready = suite is not None and bool(models) and not needs_sandbox
    reason = planned.reason
    if suite is not None and not models:
        reason = "Add at least one model. Nothing is sent until you confirm the trial count."
    elif needs_sandbox:
        ready = False
        reason = "This pack runs commands. Start it from the CLI with --sandbox."
    elif suite is not None:
        try:
            classify_tasks(skill, suite)
        except ValueError as exc:
            ready = False
            reason = str(exc)
    packs = list(suite.benchmark.packs) if suite is not None and suite.benchmark else []
    manual = sum(task.expect.manual for task in tasks)
    targets = sum(task.kind == "target" for task in tasks)
    controls = sum(task.kind == "control" for task in tasks)
    trials = len(models) * len(tasks) * runs * 2 if models and tasks else 0
    return {
        "skill": skill.name,
        "sha256": skill.sha256,
        "track": primary,
        "tracks": matched,
        "source": "benchmark",
        "suite_source": planned.source,
        "ready": ready,
        "reason": reason,
        "packs": packs,
        "targets": targets,
        "controls": controls,
        "manual": manual,
        "tasks": len(tasks),
        "models": models,
        "runs": runs,
        "trials": trials,
        "synthesis_calls": 0,
        "brief": None,
        "has_external_deps": bool(ext_issue),
        "formula": f"{len(models)} models × {len(tasks)} tasks × {runs} repeats × 2 arms",
    }


class _ActiveCheck:
    def __init__(self) -> None:
        self.state = "idle"
        self.stage = "idle"
        self.completed = 0
        self.total = 0
        self.run_id: str | None = None
        self.skill: str | None = None
        self.source: str = "benchmark"
        self.models: list[str] = []
        self.error: str | None = None
        self.trials = 0
        self.events: list[dict[str, object]] = []
        self.cancel_event = threading.Event()

    def push_event(self, kind: str, message: str, **extra: object) -> None:
        item: dict[str, object] = {"time": _now_iso(), "kind": kind, "message": message}
        item.update(extra)
        self.events.append(item)
        if len(self.events) > _MAX_EVENTS:
            del self.events[:-_MAX_EVENTS]

    def public(self) -> dict[str, object]:
        return {
            "state": self.state,
            "stage": self.stage,
            "completed": self.completed,
            "total": self.total,
            "run_id": self.run_id,
            "skill": self.skill,
            "source": self.source,
            "models": list(self.models),
            "error": self.error,
            "trials": self.trials,
            "cancelling": self.cancel_event.is_set() and self.state == "running",
            "events": list(self.events),
        }


class _ActiveJudge:
    def __init__(self) -> None:
        self.state = "idle"
        self.completed = 0
        self.total = 0
        self.run_id: str | None = None
        self.model: str | None = None
        self.error: str | None = None
        self.summary: dict[str, object] | None = None

    def public(self) -> dict[str, object]:
        return {
            "state": self.state,
            "completed": self.completed,
            "total": self.total,
            "run_id": self.run_id,
            "model": self.model,
            "error": self.error,
            "summary": self.summary,
        }


def _has_env_key(*names: str) -> bool:
    return any(bool(os.environ.get(name, "").strip()) for name in names)


def _environment_status() -> dict[str, object]:
    browser = visual.find_browser()
    sb = sandbox.sandbox_status()
    return {
        "codex_cli": bool(shutil.which("codex")),
        "claude_cli": bool(shutil.which("claude")),
        "visual_browser": bool(browser),
        "docker_sandbox": bool(sb["docker_available"]),
        "docker_version": sb["docker_version"],
        "local_sandbox": True,
        "credentials": {
            "codex_api_key": _has_env_key("CODEX_API_KEY"),
            "anthropic_api_key": _has_env_key("ANTHROPIC_API_KEY"),
            "gemini_api_key": _has_env_key("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "compat_api_key": _has_env_key("SKILLABL8_API_KEY", "OPENAI_API_KEY"),
            "compat_base_url": _has_env_key("SKILLABL8_BASE_URL"),
        },
    }


def _infer_track(plan: Experiment) -> TrackId:
    if plan.track is not None:
        return plan.track
    if plan.suite.benchmark:
        for pack in plan.suite.benchmark.packs:
            if pack in benchmarks.BENCHMARKS:
                return benchmarks.BENCHMARKS[pack].track
    if gen := plan.suite.generation:
        if gen.profile == "csv":
            return "knowledge"
        if gen.profile in ("property", "test_design", "review", "refactor"):
            return "workflow"
        if any(r.modality == "visual" for r in gen.rubrics.values()):
            return "visual"
    if (plan.skill.path / "SKILL.md").is_file():
        try:
            return classify_tracks(plan.skill)[0]
        except ValueError:
            pass
    return "workflow"


def _suite_meta(plan: Experiment) -> dict[str, object]:
    targets = 0
    controls = 0
    eval_names: set[str] = set()
    rubrics = plan.suite.all_rubrics
    for task in plan.suite.tasks:
        is_ctrl = task.kind == "control" or (
            task.id in rubrics and bool(rubrics[task.id].control)
        )
        if is_ctrl:
            controls += 1
        else:
            targets += 1
        eval_names.update(task.expect.evaluators)
    return {
        "suite_targets": targets,
        "suite_controls": controls,
        "runs": plan.runs,
        "benchmark_id": (
            ",".join(plan.suite.benchmark.packs)
            if plan.suite.benchmark and plan.suite.benchmark.packs
            else None
        ),
        "evaluators": sorted(eval_names),
    }


def _public_run(
    report: Report,
    *,
    plan: Experiment,
    track: TrackId,
    has_saved_review: bool,
    has_manual_tasks: bool,
    has_saved_judge: bool,
    judge: dict[str, object] | None,
) -> dict:
    """Project a verified Report into strictly public aggregates (no prompts, answers, or paths)."""
    models_data: dict[str, dict] = {}
    for m in report.models:
        assess = report.assessments[m]
        summ = report.summaries[m]
        metrics = report.metrics[m]
        dec = report.decisions.get(m)
        if dec is None and report.agent != "demo":
            dec = decide(
                "audit",
                assess,
                metrics,
                complete=report.status == "complete" and not summ.incomplete_pairs,
            )
        targets = assess.decision_targets or assess.targets
        reads = assess.decision_reads or assess.target_reads
        total_reads = reads.verified + reads.partial + reads.not_observed + reads.unknown
        demo_action: str | None = None
        demo_reason: str | None = None
        demo_confidence: str | None = None
        demo_internalized = assess.internalized
        if report.agent == "demo" and report.purpose == "audit":
            base_r = targets.baseline_rate
            delta_r = targets.delta
            if assess.control_regressions or (delta_r is not None and delta_r <= -0.3):
                demo_action = "remove"
                demo_confidence = "medium"
                demo_reason = f"[Demo] Simulated regression ({(delta_r or 0) * 100:+.1f} pp)" + (
                    " with adjacent control interference — disable on this model."
                    if assess.control_regressions
                    else " — remove on this model."
                )
            elif (
                base_r is not None
                and base_r >= 0.85
                and (delta_r is None or delta_r <= 0.05)
                and reads.verified > 0
            ):
                demo_action = "retire"
                demo_confidence = "high"
                demo_internalized = True
                demo_reason = (
                    f"[Demo] Baseline already passed {base_r * 100:.0f}% with verified reads "
                    "and no added lift — model internalized this skill."
                )
            elif delta_r is not None and delta_r >= 0.35 and reads.verified > 0:
                demo_action = "keep"
                demo_confidence = "high"
                demo_reason = (
                    f"[Demo] Clear simulated lift ({delta_r * 100:+.1f} pp) with verified reads "
                    "and zero control regressions."
                )
            else:
                demo_action = "review"
                demo_confidence = "low"
                demo_reason = (
                    "[Demo] Small or mixed simulated difference — needs more repeats or review."
                )
        tasks_list = [
            {
                "task_id": tid,
                "baseline_passes": ts.baseline_passes,
                "enabled_passes": ts.enabled_passes,
                "complete_pairs": ts.complete_pairs,
                "delta": (
                    (ts.enabled_passes - ts.baseline_passes) / ts.complete_pairs
                    if ts.complete_pairs
                    else None
                ),
            }
            for tid, ts in (targets.per_task or summ.per_task).items()
        ]
        before_m, after_m = metrics["baseline"], metrics["enabled"]
        tok_delta = (
            dec.tokens_delta
            if dec is not None
            else (
                after_m.tokens - before_m.tokens
                if before_m.tokens is not None and after_m.tokens is not None
                else None
            )
        )
        lat_delta = (
            dec.latency_delta_ms
            if dec is not None
            else (
                after_m.elapsed_ms - before_m.elapsed_ms
                if before_m.elapsed_ms is not None and after_m.elapsed_ms is not None
                else None
            )
        )
        models_data[m] = {
            "action": demo_action or (dec.action if dec else "review"),
            "effect": dec.effect if dec else targets.verdict,
            "confidence": demo_confidence or (dec.confidence if dec else assess.confidence),
            "evidence_basis": dec.evidence_basis if dec else assess.evidence_basis,
            "internalized": demo_internalized,
            "reason": demo_reason or (dec.reason if dec else assess.reason),
            "baseline_rate": targets.baseline_rate,
            "enabled_rate": targets.enabled_rate,
            "target_delta": targets.delta,
            "p_value": targets.p_value,
            "task_wins": targets.task_wins,
            "task_losses": targets.task_losses,
            "ties": targets.ties,
            "verified_reads": reads.verified,
            "partial_reads": reads.partial,
            "not_observed_reads": reads.not_observed,
            "total_reads": total_reads,
            "control_regressions": len(assess.control_regressions),
            "tokens_delta": tok_delta,
            "latency_delta_ms": lat_delta,
            "tasks": tasks_list,
        }
    smeta = _suite_meta(plan)
    return {
        "id": report.id,
        "created": report.created,
        "skill": report.skill,
        "skill_sha256": report.skill_sha256,
        "suite_sha256": report.suite_sha256,
        "suite_source": report.suite_source,
        **smeta,
        "track": track,
        "purpose": report.purpose,
        "agent": report.agent,
        "models": report.models,
        "status": report.status,
        "expected": report.expected,
        "recorded": report.recorded,
        "has_manual_tasks": has_manual_tasks,
        "has_saved_review": has_saved_review,
        "has_saved_judge": has_saved_judge,
        "judge": judge,
        "upgrade": report.upgrade.model_dump(mode="json") if report.upgrade else None,
        "benchmark": report.benchmark.model_dump(mode="json") if report.benchmark else None,
        "generation": (
            {
                "profile": report.generation.profile,
                "oracle": report.generation.oracle,
                "generator_model": report.generation.generator_model,
                "blinded_from": report.generation.blinded_from,
            }
            if report.generation
            else None
        ),
        "model_results": models_data,
    }


def _awaiting_grades(run: dict) -> bool:
    if run["status"] != "complete" or not run["has_manual_tasks"] or run["has_saved_review"]:
        return False
    judge = run.get("judge") or {}
    if not isinstance(judge, dict) or judge.get("status") != "complete":
        return True
    pending = (
        judge.get("pending_pairs") or judge.get("disagreements") or judge.get("uncertain_pairs")
    )
    return bool(pending) or bool(judge.get("error"))


def _compared(store: Store, older_id: str, newer_id: str):
    review_v1, judge_v1 = _compare_grades(store, older_id)
    review_v2, judge_v2 = _compare_grades(store, newer_id)
    try:
        return compare_runs(
            store,
            older_id,
            newer_id,
            review_v1=review_v1,
            review_v2=review_v2,
            judge_v1=judge_v1,
            judge_v2=judge_v2,
        )
    except ValueError:
        if judge_v1 is None and judge_v2 is None:
            raise
        return compare_runs(
            store,
            older_id,
            newer_id,
            review_v1=review_v1,
            review_v2=review_v2,
        )


def build_snapshot(
    store: Store, *, limit: int = 200, include_environment: bool = True
) -> dict[str, object]:
    """Build the full privacy-safe Skill x Model Matrix and experiment snapshot from Store."""
    entries = store.history(limit)
    runs_public: list[dict] = []
    matrix: dict[str, dict[str, dict]] = {}
    skill_tracks: dict[str, TrackId] = {}
    skills_seen: set[str] = set()
    models_seen: set[str] = set()
    unreadable = 0
    by_suite: dict[str, list[dict]] = defaultdict(list)

    for entry in entries:
        review_path = _saved_review_path(store, entry.id)
        judge_path = _saved_judge_path(store, entry.id)
        try:
            plan, _, _, _ = store._verified(entry.id)
            has_manual = any(t.expect.manual for t in plan.suite.tasks)
            rep, review_path, judge_public = _report_with_grades(
                store, entry.id, review_path, judge_path
            )
        except ValueError:
            unreadable += 1
            continue

        judge_ok = judge_public is not None and judge_public.get("status") != "invalid"
        run_track = _infer_track(plan)
        pub = _public_run(
            rep,
            plan=plan,
            track=run_track,
            has_saved_review=review_path is not None,
            has_manual_tasks=has_manual,
            has_saved_judge=judge_ok,
            judge=judge_public,
        )
        runs_public.append(pub)
        by_suite[rep.suite_sha256].append(pub)
        skills_seen.add(rep.skill)
        skill_tracks.setdefault(rep.skill, run_track)
        for m in rep.models:
            models_seen.add(m)
            # entries are newest-first: populate matrix with the latest verified run per (skill, model).
            skill_row = matrix.setdefault(rep.skill, {})
            if m not in skill_row:
                mr = pub["model_results"][m]
                skill_row[m] = {
                    "run_id": rep.id,
                    "created": rep.created,
                    "track": run_track,
                    "skill_sha256": rep.skill_sha256,
                    "suite_sha256": rep.suite_sha256,
                    "suite_source": rep.suite_source,
                    "suite_targets": pub["suite_targets"],
                    "suite_controls": pub["suite_controls"],
                    "runs": pub["runs"],
                    "benchmark_id": pub["benchmark_id"],
                    "evaluators": pub["evaluators"],
                    "agent": rep.agent,
                    "has_manual_tasks": has_manual,
                    "has_saved_review": review_path is not None,
                    "has_saved_judge": judge_ok,
                    "judge": judge_public,
                    **mr,
                }

    # Build auto-detected compatible v1 -> v2 comparison pairs sharing suite_sha256.
    compare_candidates: list[dict] = []
    precomputed_compares: list[dict] = []
    for suite_hash, group in by_suite.items():
        if len(group) < 2:
            continue
        for i in range(min(len(group), 8)):
            for j in range(i + 1, min(len(group), 8)):
                newer, older = group[i], group[j]
                shared = [m for m in newer["models"] if m in set(older["models"])]
                if not shared:
                    continue
                compare_candidates.append(
                    {
                        "from_run": older["id"],
                        "to_run": newer["id"],
                        "v1_skill": older["skill"],
                        "v2_skill": newer["skill"],
                        "v1_sha256": older["skill_sha256"][:10],
                        "v2_sha256": newer["skill_sha256"][:10],
                        "suite_sha256": suite_hash[:12],
                        "models": shared,
                    }
                )
                if len(precomputed_compares) < 12:
                    try:
                        precomputed_compares.append(
                            _compared(store, older["id"], newer["id"]).model_dump(mode="json")
                        )
                    except ValueError:
                        pass

    keep_cells = retire_cells = remove_cells = review_cells = 0
    for row in matrix.values():
        for cell in row.values():
            act = cell["action"]
            if act in ("keep", "install"):
                keep_cells += 1
            elif act == "retire":
                retire_cells += 1
            elif act == "remove":
                remove_cells += 1
            else:
                review_cells += 1

    track_summary: list[dict[str, object]] = []
    for tid, spec in TRACKS.items():
        t_skills = [sk for sk in skills_seen if skill_tracks.get(sk) == tid]
        t_cells = [cell for sk in t_skills for cell in matrix.get(sk, {}).values()]
        deltas = [float(c["target_delta"]) for c in t_cells if c.get("target_delta") is not None]
        track_summary.append(
            {
                "id": tid,
                "title": spec.title,
                "internalization_risk": spec.internalization_risk,
                "skills_count": len(t_skills),
                "cells_count": len(t_cells),
                "keep_cells": sum(c["action"] in ("keep", "install") for c in t_cells),
                "retire_cells": sum(c["action"] == "retire" for c in t_cells),
                "remove_cells": sum(c["action"] == "remove" for c in t_cells),
                "review_cells": sum(c["action"] in ("review", "skip") for c in t_cells),
                "avg_delta": (sum(deltas) / len(deltas)) if deltas else None,
            }
        )

    pending_blind = sum(1 for run in runs_public if _awaiting_grades(run))
    judged_runs = sum(1 for run in runs_public if run["has_saved_judge"])
    snapshot: dict[str, object] = {
        "version": 2,
        "kpis": {
            "total_runs": len(runs_public),
            "unreadable_runs": unreadable,
            "skills_count": len(skills_seen),
            "models_count": len(models_seen),
            "keep_cells": keep_cells,
            "retire_cells": retire_cells,
            "remove_cells": remove_cells,
            "review_cells": review_cells,
            "pending_blind_runs": pending_blind,
            "judged_runs": judged_runs,
        },
        "tracks": track_catalog(),
        "track_summary": track_summary,
        "skill_tracks": skill_tracks,
        "skills": sorted(skills_seen),
        "models": sorted(models_seen),
        "matrix": matrix,
        "runs": runs_public,
        "compare_candidates": compare_candidates[:30],
        "precomputed_compares": precomputed_compares,
        "benchmarks": benchmarks.catalog()["benchmarks"],
    }
    if include_environment:
        snapshot["environment"] = _environment_status()
    return snapshot


def _render_workbench_page(
    snapshot: dict[str, object],
    *,
    live: bool,
    lan: bool = False,
    authorized: bool = True,
    config: WorkbenchConfig | None = None,
) -> str:
    template = files("skillabl8").joinpath("workbench.html").read_text(encoding="utf-8")
    boot: dict[str, object] = {
        "live": live,
        "lan": lan,
        "authorized": authorized,
        "snapshot": snapshot,
    }
    if config is not None and authorized:
        boot["config"] = config.model_dump(mode="json")
    payload = json.dumps(boot, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    return template.replace("/*SKILLABL8_WORKBENCH_DATA*/", payload, 1)


def export_workbench_html(store: Store, destination: Path, *, limit: int = 200) -> Path:
    """Export a standalone static Skill x Model matrix & leaderboard HTML file."""
    target = destination.expanduser().absolute()
    if target.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Choose an .html or .htm file for the workbench export.")
    snapshot = build_snapshot(store, limit=limit, include_environment=False)
    page = _render_workbench_page(snapshot, live=False, lan=False, authorized=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as handle:
            handle.write(page)
    except FileExistsError as exc:
        raise ValueError(f"{target} already exists. Choose a new filename.") from exc
    return target


def _blind_pairs_payload(store: Store, run_id: str) -> dict[str, object]:
    plan, actual, checksum, errors = store._verified(run_id)
    if errors or checksum is None:
        raise ValueError("Only complete, verified runs support blind review.")
    form, _ = blind_form(plan, actual, checksum)
    existing_marks: dict[str, dict[str, bool | None]] = {}
    if saved := _saved_review_path(store, run_id):
        try:
            saved_data = json.loads(saved.read_text(encoding="utf-8"))
            for p in saved_data.get("pairs", []):
                existing_marks[p["pair_id"]] = {
                    "A": p.get("A", {}).get("passed"),
                    "B": p.get("B", {}).get("passed"),
                }
        except (OSError, ValueError, KeyError):
            pass

    renders: dict[str, dict] = {}
    renderer_name: str | None = None
    render_error: str | None = None
    visual_pairs = [p for p in form.pairs if p.modality == "visual"]
    if visual_pairs:
        try:
            renderer_name, rendered = render_visual_pairs(visual_pairs)
            for pid, (left, right) in rendered.items():
                renders[pid] = {
                    "A": {
                        "status": left.status,
                        "captures": [
                            {
                                "metrics": c.metrics.model_dump(),
                                "data_url": "data:image/png;base64,"
                                + base64.b64encode(c.png).decode("ascii"),
                            }
                            for c in left.captures
                        ],
                    },
                    "B": {
                        "status": right.status,
                        "captures": [
                            {
                                "metrics": c.metrics.model_dump(),
                                "data_url": "data:image/png;base64,"
                                + base64.b64encode(c.png).decode("ascii"),
                            }
                            for c in right.captures
                        ],
                    },
                }
        except (ValueError, OSError, RuntimeError) as exc:
            render_error = str(exc)

    pairs_out = []
    for pair in form.pairs:
        saved_m = existing_marks.get(pair.pair_id, {})
        row = pair.model_dump()
        row["A"]["passed"] = saved_m.get("A")
        row["B"]["passed"] = saved_m.get("B")
        pairs_out.append(row)
    return {
        "run_id": run_id,
        "skill": plan.skill.name,
        "renderer": renderer_name,
        "render_error": render_error,
        "pairs": pairs_out,
        "renders": renders,
    }


def _expect_summary(plan: Experiment, task_id: str) -> dict[str, object]:
    task = next((t for t in plan.suite.tasks if t.id == task_id), None)
    if task is None:
        return {"evaluators": [], "manual": False, "criteria": []}
    rubric = plan.suite.all_rubrics.get(task_id)
    out: dict[str, object] = {
        "evaluators": list(task.expect.evaluators),
        "manual": bool(task.expect.manual),
        "criteria": list(rubric.criteria) if rubric else [],
    }
    if task.expect.answer is not None:
        out["answer"] = task.expect.answer
    if task.expect.contains:
        out["contains"] = list(task.expect.contains)
    if task.expect.files:
        out["files"] = sorted(task.expect.files.keys())
    if task.expect.command is not None:
        out["command"] = " ".join(task.expect.command.run)
    return out


def _trial_public(trial) -> dict[str, object] | None:
    if trial is None:
        return None
    data: dict[str, object] = {
        "passed": trial.passed,
        "answer": trial.answer,
        "checks": dict(trial.checks),
        "input_tokens": trial.input_tokens,
        "output_tokens": trial.output_tokens,
        "elapsed_ms": trial.elapsed_ms,
        "skill_read": trial.skill_read,
        "skill_read_evidence": trial.skill_read_evidence,
        "error": trial.error,
    }
    if trial.sandbox is not None:
        data["sandbox"] = {
            "backend": trial.sandbox.backend,
            "exit_code": trial.sandbox.exit_code,
            "passed": trial.sandbox.passed,
            "timed_out": trial.sandbox.timed_out,
        }
    return data


def _case_evidence_payload(
    store: Store, run_id: str, model: str, task_id: str, *, authorized: bool
) -> dict[str, object]:
    plan, actual, _, _ = store._verified(run_id)
    if plan.agent != "demo" and not authorized:
        raise PermissionError("Unlock operator mode to inspect private task transcripts.")
    if model not in plan.models:
        raise ValueError(f"Model {model!r} is not part of run {run_id}.")
    task = next((t for t in plan.suite.tasks if t.id == task_id), None)
    if task is None:
        raise ValueError(f"Task {task_id!r} not found in run {run_id}.")
    smeta = _suite_meta(plan)
    pairs: list[dict[str, object]] = []
    for rep_idx in range(1, plan.runs + 1):
        base_t = actual.get((model, task_id, rep_idx, "baseline"))
        en_t = actual.get((model, task_id, rep_idx, "enabled"))
        pairs.append(
            {
                "repeat": rep_idx,
                "baseline": _trial_public(base_t),
                "enabled": _trial_public(en_t),
            }
        )
    rubric = plan.suite.all_rubrics.get(task_id)
    kind = "control" if (task.kind == "control" or (rubric and rubric.control)) else task.kind
    return {
        "run_id": plan.id,
        "skill": plan.skill.name,
        "skill_sha256": plan.skill.sha256[:12],
        "track": _infer_track(plan),
        "agent": plan.agent,
        "model": model,
        "task_id": task.id,
        "kind": kind,
        "prompt": task.prompt,
        "expect": _expect_summary(plan, task.id),
        "suite_source": plan.suite_source,
        **smeta,
        "pairs": pairs,
    }


def _suite_overview_payload(
    store: Store, run_id: str, *, authorized: bool
) -> dict[str, object]:
    plan, actual, _, _ = store._verified(run_id)
    if plan.agent != "demo" and not authorized:
        raise PermissionError("Unlock operator mode to inspect private eval suite tasks.")
    smeta = _suite_meta(plan)
    rubrics = plan.suite.all_rubrics
    tasks_out: list[dict[str, object]] = []
    for task in plan.suite.tasks:
        is_ctrl = task.kind == "control" or (
            task.id in rubrics and bool(rubrics[task.id].control)
        )
        per_model: dict[str, dict[str, int]] = {}
        for m in plan.models:
            bp = ep = cp = 0
            for r in range(1, plan.runs + 1):
                bt = actual.get((m, task.id, r, "baseline"))
                et = actual.get((m, task.id, r, "enabled"))
                if bt and et and bt.passed is not None and et.passed is not None:
                    cp += 1
                    bp += int(bt.passed)
                    ep += int(et.passed)
            per_model[m] = {"baseline_passes": bp, "enabled_passes": ep, "complete_pairs": cp}
        tasks_out.append(
            {
                "task_id": task.id,
                "kind": "control" if is_ctrl else task.kind,
                "prompt": task.prompt,
                "expect": _expect_summary(plan, task.id),
                "per_model": per_model,
            }
        )
    return {
        "run_id": plan.id,
        "skill": plan.skill.name,
        "skill_sha256": plan.skill.sha256[:12],
        "suite_sha256": plan.suite.sha256[:12],
        "suite_source": plan.suite_source,
        "track": _infer_track(plan),
        "agent": plan.agent,
        "models": list(plan.models),
        **smeta,
        "tasks": tasks_out,
    }


def _apply_blind_marks(store: Store, run_id: str, marks: dict) -> dict[str, object]:
    plan, actual, checksum, errors = store._verified(run_id)
    if errors or checksum is None:
        raise ValueError("Only complete, verified runs support blind review.")
    form, _ = blind_form(plan, actual, checksum)
    for pair in form.pairs:
        entry = marks.get(pair.pair_id)
        if not isinstance(entry, dict):
            raise ValueError(f"Missing grades for pair {pair.pair_id}.")
        a_val, b_val = entry.get("A"), entry.get("B")
        if type(a_val) is not bool or type(b_val) is not bool:
            raise ValueError("Every pair requires boolean A and B pass/fail grades.")
        pair.A.passed = a_val
        pair.B.passed = b_val

    dest = store.root / run_id / _REVIEW_FILENAME
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(
        dir=dest.parent, mode="w", encoding="utf-8", delete=False
    ) as tmp_handle:
        tmp_path = Path(tmp_handle.name)
        tmp_handle.write(form.model_dump_json(indent=2) + "\n")
        tmp_handle.flush()
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(dest)

    store.report(run_id, review_in=dest)
    return {"saved": True, "run_id": run_id, "snapshot": build_snapshot(store)}


def _models_field(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Models must be a list of model IDs.")
    return value


def _make_agent(
    factory: Callable[..., Agent],
    kind: str,
    *,
    provider: str | None,
    base_url: str | None,
    retries: int,
) -> Agent:
    sig = inspect.signature(factory)
    if "provider" in sig.parameters:
        return factory(kind, provider=provider, base_url=base_url, retries=retries)
    return factory(kind)


def _start_check(
    store: Store,
    job: _ActiveCheck,
    lock: threading.Lock,
    payload: dict,
    *,
    roots: list[Path] | None,
    agent_factory: Callable[..., Agent],
    redact_errors: bool = False,
) -> dict[str, object]:
    if payload.get("confirm") is not True:
        raise ValueError("Confirm the trial count before starting. Nothing has been sent.")
    kind = payload.get("agent") or "codex"
    if not isinstance(kind, str) or kind not in _AGENTS:
        raise ValueError("Choose codex, claude, or api.")
    src = _validate_source(str(payload.get("source") or "benchmark"))
    runs = _whole_number(payload.get("runs", 1), "Repeats")
    retries = _whole_number(payload.get("retries", 2), "Retries")
    if retries < 0 or retries > 5:
        raise ValueError("Retries must be between 0 and 5.")
    raw_provider = str(payload.get("provider") or "").strip().lower()
    if raw_provider not in _PROVIDERS:
        raise ValueError("Unknown provider. Choose openai, anthropic, gemini, or openai-compat.")
    provider = raw_provider or None
    base_url = str(payload.get("base_url") or "").strip() or None
    generator_model = str(payload.get("generator_model") or "").strip()
    universal_cases = _whole_number(payload.get("universal_cases", 8), "Universal cases")
    modality = str(payload.get("modality") or "auto").strip().lower()
    allow_external = bool(payload.get("allow_external", False))

    preview = preview_check(
        str(payload.get("skill") or ""),
        source=src,
        benchmark=str(payload.get("benchmark") or "auto"),
        models=_models_field(payload.get("models")),
        runs=runs,
        generator_model=generator_model,
        universal_cases=universal_cases,
        modality=modality,
        allow_external=allow_external,
        roots=roots,
    )
    if not preview["ready"]:
        raise ValueError(str(preview["reason"]))
    expected = _whole_number(payload.get("trials"), "Trial count")
    if expected != preview["trials"]:
        raise ValueError("The plan changed. Review the trial count again.")

    skill = resolve_skill(str(payload["skill"]).strip(), _skill_roots(roots))
    raw_track = preview["track"]
    track: TrackId | None = (
        cast(TrackId, raw_track) if isinstance(raw_track, str) and raw_track in TRACKS else None
    )
    model_names = preview["models"]
    if not isinstance(model_names, list) or not all(isinstance(item, str) for item in model_names):
        raise ValueError("Choose a model.")

    agent = _make_agent(agent_factory, kind, provider=provider, base_url=base_url, retries=retries)

    # Pre-build deterministic / author suites synchronously so validation errors return 400 immediately.
    prebuilt_suite = None
    prebuilt_evidence = None
    if src == "benchmark":
        planned = benchmarks.plan_benchmarks(
            ["auto"]
            if payload.get("benchmark") in (None, "", "auto")
            else [str(payload["benchmark"])],
            classify(skill),
            generate(skill),
        )
        if planned.suite is None:
            raise ValueError(planned.reason)
        prebuilt_suite = planned.suite
        prebuilt_evidence = classify_tasks(skill, prebuilt_suite)
    elif src == "author":
        draft = author.inspect_author(skill)
        prebuilt_suite = draft.attach(skill, None)
        prebuilt_evidence = classify_tasks(skill, prebuilt_suite)

    with lock:
        if job.state == "running":
            raise RuntimeError("A check is already running.")
        job.state = "running"
        job.stage = "synthesizing" if src == "universal" else "running"
        job.completed = 0
        job.total = int(expected)
        job.trials = int(expected)
        job.run_id = None
        job.skill = skill.name
        job.source = src
        job.models = list(model_names)
        job.error = None
        job.events = []
        job.cancel_event = threading.Event()
        job.push_event(
            "start",
            f"Starting {src} check for {skill.name} across {', '.join(model_names)} ({expected} trials)",
        )

    def worker() -> None:
        exp_id: str | None = None
        try:
            suite = prebuilt_suite
            evidence = prebuilt_evidence
            if src == "universal":
                with lock:
                    job.push_event(
                        "stage",
                        f"Stage 2 blind synthesis via {generator_model} ({universal_cases} tasks)…",
                    )
                brief = synthesize.extract_brief_local(
                    skill, modality=cast(Literal["auto", "text", "visual"], modality)
                )
                controls = 2
                targets = universal_cases - controls
                candidate = synthesize.build_universal(
                    skill,
                    brief,
                    targets=targets,
                    controls=controls,
                    seed=1,
                    generator=generator_model,
                    timeout=120,
                    provider=provider,
                    base_url=base_url,
                    retries=retries,
                    allow_external=allow_external,
                )
                suite = candidate.suite
                evidence = candidate.finding.task_evidence
                if suite is None:
                    raise ValueError("Universal synthesis returned no suite.")
                with lock:
                    job.stage = "running"
                    job.push_event(
                        "stage",
                        f"Synthesized {len(suite.tasks)} blind tasks (SHA {suite.sha256[:10]}). Launching paired trials…",
                    )

            assert suite is not None
            experiment = Experiment(
                purpose="audit",
                track=track,
                skill=skill,
                suite=suite,
                suite_source=str(preview["suite_source"]),
                task_evidence=evidence or classify_tasks(skill, suite),
                models=model_names,
                agent=agent.name,
                agent_version=agent.version,
                runs=runs,
                jobs=1,
                timeout=180,
            )
            exp_id = experiment.id
            with lock:
                job.run_id = exp_id
                job.total = experiment.count
                job.trials = experiment.count

            with store.record(experiment) as save:

                def counted(trial) -> None:
                    save(trial)
                    status_tag = (
                        "error"
                        if trial.error
                        else (
                            "manual"
                            if trial.passed is None
                            else ("pass" if trial.passed else "fail")
                        )
                    )
                    with lock:
                        job.completed += 1
                        job.push_event(
                            "trial",
                            f"{trial.model} · {trial.task_id} [{trial.arm}] → {status_tag}"
                            + (f" ({trial.elapsed_ms} ms)" if trial.elapsed_ms else ""),
                            status=status_tag,
                            model=trial.model,
                            task_id=trial.task_id,
                            arm=trial.arm,
                        )

                asyncio.run(
                    execute(
                        agent,
                        experiment,
                        counted,
                        retries=retries,
                        cancel=job.cancel_event.is_set,
                    )
                )

            with lock:
                if job.cancel_event.is_set() and job.completed < job.total:
                    job.state = "cancelled"
                    job.stage = "cancelled"
                    job.push_event(
                        "cancelled",
                        f"Cancelled after {job.completed}/{job.total} trials. Saved run {exp_id[:12]}.",
                    )
                else:
                    job.state = "complete"
                    job.stage = "complete"
                    job.push_event(
                        "complete",
                        f"Finished {job.completed}/{job.total} trials. Run {exp_id[:12]} saved.",
                    )
                job.run_id = exp_id
        except Exception as exc:
            err_msg = _public_error(exc, redact_paths=redact_errors)
            with lock:
                job.state = "failed"
                job.stage = "failed"
                job.error = err_msg
                job.run_id = exp_id
                job.push_event("error", err_msg)

    threading.Thread(target=worker, name="skillabl8-check", daemon=True).start()
    with lock:
        return job.public()


def preview_judge(store: Store, run_id: str, model: str) -> dict[str, object]:
    """Preview an LLM Judge plan for an open-ended run without calling any model."""
    clean_model = model.strip()
    if not clean_model:
        raise ValueError("Choose a judge model ID.")
    summary = store.judge(run_id).run(
        clean_model,
        run=False,
        output=None,
        resume=None,
        max_calls=100,
        timeout=90,
    )
    return {
        "run_id": run_id,
        "model": clean_model,
        "pairs": summary.pairs,
        "visual_pairs": summary.visual_pairs,
        "calls_needed": summary.planned_calls,
        "overlaps": summary.overlaps,
        "generator_overlap": summary.generator_overlap,
        "status": summary.status,
        "ready": summary.planned_calls > 0,
    }


def _start_judge(
    store: Store,
    judge_job: _ActiveJudge,
    lock: threading.Lock,
    payload: dict,
    *,
    redact_errors: bool = False,
) -> dict[str, object]:
    if payload.get("confirm") is not True:
        raise ValueError("Confirm the judge request count before starting.")
    run_id = str(payload.get("run_id") or "").strip()
    model = str(payload.get("model") or "").strip()
    if not run_id or not model:
        raise ValueError("Provide both run_id and model.")
    retries = _whole_number(payload.get("retries", 2), "Retries")
    raw_provider = str(payload.get("provider") or "").strip().lower()
    if raw_provider not in _PROVIDERS:
        raise ValueError("Unknown provider.")
    provider = raw_provider or None
    base_url = str(payload.get("base_url") or "").strip() or None
    expected_calls = _whole_number(payload.get("calls_needed"), "Request count")

    plan_info = preview_judge(store, run_id, model)
    if expected_calls != plan_info["calls_needed"]:
        raise ValueError("Judge request count changed. Preview again before starting.")

    with lock:
        if judge_job.state == "running":
            raise RuntimeError("An LLM Judge run is already in progress.")
        judge_job.state = "running"
        judge_job.completed = 0
        judge_job.total = int(expected_calls)
        judge_job.run_id = run_id
        judge_job.model = model
        judge_job.error = None
        judge_job.summary = None

    def worker() -> None:
        staging = store.root / run_id / f".judge-staging-{secrets.token_hex(6)}.json"
        final_dest = store.root / run_id / _JUDGE_FILENAME
        try:
            batch = store.judge(run_id)

            def on_progress(done: int, total: int) -> None:
                with lock:
                    judge_job.completed = done
                    judge_job.total = total

            summary = batch.run(
                model,
                run=True,
                output=staging,
                resume=None,
                max_calls=max(100, int(expected_calls)),
                timeout=90,
                progress=on_progress,
                provider=provider,
                base_url=base_url,
                retries=retries,
            )
            if staging.is_file():
                os.chmod(staging, 0o600)
                staging.replace(final_dest)
            with lock:
                judge_job.state = "complete" if summary.status == "complete" else "failed"
                judge_job.error = summary.error
                judge_job.summary = summary.model_dump(mode="json")
        except Exception as exc:
            staging.unlink(missing_ok=True)
            with lock:
                judge_job.state = "failed"
                judge_job.error = _public_error(exc, redact_paths=redact_errors)

    threading.Thread(target=worker, name="skillabl8-judge", daemon=True).start()
    with lock:
        return judge_job.public()


def create_workbench_server(
    store: Store,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    lan: bool = False,
    operator_token: str | None = None,
    skill_roots: list[Path] | None = None,
    agent_factory: Callable[..., Agent] | None = None,
) -> WorkbenchServer:
    """Create the SkillAbl8 Workbench HTTP server.

    By default binds to loopback only with full local operator access.
    With lan=True, binds to LAN/0.0.0.0 in read-only mode and protects all
    private/paid routes with an operator Bearer token.
    """
    if not lan and host not in _LOOPBACK_HOSTS:
        raise ValueError(
            "Workbench server binds to localhost / 127.0.0.1 only for privacy. "
            "Pass --lan to expose read-only dashboards with token-protected operator mode."
        )
    effective_host = "0.0.0.0" if lan and host == "127.0.0.1" else host
    token = (operator_token or secrets.token_urlsafe(24)) if lan else None

    factory: Callable[..., Agent] = agent_factory or build_agent
    job = _ActiveCheck()
    judge_job = _ActiveJudge()
    lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

        def _is_authorized(self) -> bool:
            if not lan:
                return True
            assert token is not None
            header = (self.headers.get("Authorization") or "").strip()
            presented = ""
            if header.lower().startswith("bearer "):
                presented = header[7:].strip()
            else:
                presented = (self.headers.get("X-SkillAbl8-Token") or "").strip()
            return bool(presented) and secrets.compare_digest(presented, token)

        def _require_operator(self) -> bool:
            if self._is_authorized():
                return True
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "Operator token required in LAN mode.", "lan": True},
            )
            return False

        def _send(
            self,
            status: int,
            content_type: str,
            body: bytes,
            *,
            csp: bool = False,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if csp:
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                    "script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'",
                )
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, data: object) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            try:
                if parsed.path in ("/", "/index.html"):
                    authed = not lan
                    snap = build_snapshot(store, include_environment=authed)
                    cfg = load_config(store.root) if authed else None
                    html = _render_workbench_page(
                        snap, live=True, lan=lan, authorized=authed, config=cfg
                    ).encode("utf-8")
                    self._send(HTTPStatus.OK, "text/html; charset=utf-8", html, csp=True)
                    return
                if parsed.path == "/api/auth/status":
                    self._send_json(
                        HTTPStatus.OK, {"lan": lan, "authorized": self._is_authorized()}
                    )
                    return
                if parsed.path == "/api/snapshot":
                    authed = self._is_authorized()
                    self._send_json(
                        HTTPStatus.OK, build_snapshot(store, include_environment=authed)
                    )
                    return
                if parsed.path == "/api/export.html":
                    snap = build_snapshot(store, include_environment=False)
                    page = _render_workbench_page(
                        snap, live=False, lan=False, authorized=False
                    ).encode("utf-8")
                    self._send(
                        HTTPStatus.OK,
                        "text/html; charset=utf-8",
                        page,
                        csp=True,
                        extra_headers={
                            "Content-Disposition": 'attachment; filename="skillabl8-workbench.html"'
                        },
                    )
                    return
                if parsed.path == "/api/compare":
                    from_run = (qs.get("from_run") or [""])[0].strip()
                    to_run = (qs.get("to_run") or [""])[0].strip()
                    if not from_run or not to_run:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Specify both from_run and to_run query parameters."},
                        )
                        return
                    self._send_json(
                        HTTPStatus.OK, _compared(store, from_run, to_run).model_dump(mode="json")
                    )
                    return

                if parsed.path == "/api/case":
                    run_id = (qs.get("run_id") or [""])[0].strip()
                    model = (qs.get("model") or [""])[0].strip()
                    task_id = (qs.get("task_id") or [""])[0].strip()
                    if not run_id or not model or not task_id:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Specify run_id, model, and task_id query parameters."},
                        )
                        return
                    self._send_json(
                        HTTPStatus.OK,
                        _case_evidence_payload(
                            store, run_id, model, task_id, authorized=self._is_authorized()
                        ),
                    )
                    return
                if parsed.path == "/api/suite":
                    run_id = (qs.get("run_id") or [""])[0].strip()
                    if not run_id:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST, {"error": "Specify run_id query parameter."}
                        )
                        return
                    self._send_json(
                        HTTPStatus.OK,
                        _suite_overview_payload(store, run_id, authorized=self._is_authorized()),
                    )
                    return

                # Operator-only GET endpoints below
                if not self._require_operator():
                    return
                if parsed.path == "/api/skills":
                    self._send_json(HTTPStatus.OK, list_installed_skills(skill_roots))
                    return
                if parsed.path == "/api/config":
                    self._send_json(HTTPStatus.OK, load_config(store.root).model_dump(mode="json"))
                    return
                if parsed.path == "/api/runs/active":
                    with lock:
                        self._send_json(HTTPStatus.OK, job.public())
                    return
                if parsed.path == "/api/judge/active":
                    with lock:
                        self._send_json(HTTPStatus.OK, judge_job.public())
                    return
                if parsed.path == "/api/review/pairs":
                    run_id = (qs.get("run_id") or [""])[0].strip()
                    if not run_id:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST, {"error": "Specify run_id query parameter."}
                        )
                        return
                    self._send_json(HTTPStatus.OK, _blind_pairs_payload(store, run_id))
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
            except PermissionError as exc:
                self._send_json(
                    HTTPStatus.FORBIDDEN, {"error": str(exc), "locked": True}
                )
            except ValueError as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"error": _public_error(exc, redact_paths=lan)}
                )
            except Exception:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."}
                )

        def _read_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            if length == 0:
                return {}
            if length < 0 or length > _MAX_POST_BYTES:
                raise ValueError("Invalid request body size.")
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError("Expected a JSON object.") from exc
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object.")
            return payload

        def do_PUT(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/config":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return
            if not self._require_operator():
                return
            try:
                payload = self._read_body()
                cfg = WorkbenchConfig.model_validate(payload)
                save_config(store.root, cfg)
                self._send_json(HTTPStatus.OK, cfg.model_dump(mode="json"))
            except ValueError as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"error": _public_error(exc, redact_paths=lan)}
                )
            except Exception:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."}
                )

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            try:
                payload = self._read_body()
                if parsed.path == "/api/auth/verify":
                    if not lan:
                        self._send_json(HTTPStatus.OK, {"lan": False, "authorized": True})
                        return
                    assert token is not None
                    candidate = str(payload.get("token") or "").strip()
                    if candidate and secrets.compare_digest(candidate, token):
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "lan": True,
                                "authorized": True,
                                "config": load_config(store.root).model_dump(mode="json"),
                                "snapshot": build_snapshot(store, include_environment=True),
                            },
                        )
                        return
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid operator token."})
                    return

                if not self._require_operator():
                    return

                if parsed.path == "/api/config":
                    cfg = WorkbenchConfig.model_validate(payload)
                    save_config(store.root, cfg)
                    self._send_json(HTTPStatus.OK, cfg.model_dump(mode="json"))
                    return
                if parsed.path == "/api/runs/preview":
                    preview = preview_check(
                        str(payload.get("skill") or ""),
                        source=str(payload.get("source") or "benchmark"),
                        benchmark=str(payload.get("benchmark") or "auto"),
                        models=_models_field(payload.get("models")),
                        runs=_whole_number(payload.get("runs", 1), "Repeats"),
                        generator_model=str(payload.get("generator_model") or ""),
                        universal_cases=_whole_number(
                            payload.get("universal_cases", 8), "Universal cases"
                        ),
                        modality=str(payload.get("modality") or "auto"),
                        allow_external=bool(payload.get("allow_external", False)),
                        roots=skill_roots,
                    )
                    self._send_json(HTTPStatus.OK, preview)
                    return
                if parsed.path == "/api/runs":
                    try:
                        started = _start_check(
                            store,
                            job,
                            lock,
                            payload,
                            roots=skill_roots,
                            agent_factory=factory,
                            redact_errors=lan,
                        )
                    except RuntimeError as exc:
                        self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                        return
                    self._send_json(HTTPStatus.OK, started)
                    return
                if parsed.path == "/api/runs/cancel":
                    with lock:
                        if job.state == "running":
                            job.cancel_event.set()
                            job.push_event("cancelling", "Cancellation requested by operator…")
                        self._send_json(HTTPStatus.OK, job.public())
                    return
                if parsed.path == "/api/judge/preview":
                    info = preview_judge(
                        store,
                        str(payload.get("run_id") or "").strip(),
                        str(payload.get("model") or "").strip(),
                    )
                    self._send_json(HTTPStatus.OK, info)
                    return
                if parsed.path == "/api/judge/start":
                    try:
                        started = _start_judge(store, judge_job, lock, payload, redact_errors=lan)
                    except RuntimeError as exc:
                        self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                        return
                    self._send_json(HTTPStatus.OK, started)
                    return
                if parsed.path != "/api/review/apply":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                    return
                run_id = payload.get("run_id")
                marks = payload.get("marks")
                if not isinstance(run_id, str) or not isinstance(marks, dict):
                    raise ValueError("Expected run_id string and marks object.")
                res = _apply_blind_marks(store, run_id, marks)
                self._send_json(HTTPStatus.OK, res)
            except ValueError as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"error": _public_error(exc, redact_paths=lan)}
                )
            except Exception:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."}
                )

    server = WorkbenchServer((effective_host, port), _Handler)
    server.lan = lan
    server.operator_token = token
    return server
