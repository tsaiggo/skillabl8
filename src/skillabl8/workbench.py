"""Local Web evaluation workbench server (127.0.0.1) and privacy-safe static matrix exporter."""

from __future__ import annotations

import base64
import json
import os
import shutil
from collections import defaultdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlparse

from . import benchmarks, sandbox, visual
from .author_review import blind_form, render_visual_pairs
from .capabilities import TRACKS, TrackId, classify_tracks, track_catalog
from .compare import compare_runs
from .decisions import decide
from .engine import Experiment
from .store import Report, Store

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_REVIEW_FILENAME = "workbench_review.json"
_MAX_POST_BYTES = 2 * 1024 * 1024


def _saved_review_path(store: Store, run_id: str) -> Path | None:
    path = store.root / run_id / _REVIEW_FILENAME
    return path if path.is_file() else None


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


def _public_run(
    report: Report, *, track: TrackId, has_saved_review: bool, has_manual_tasks: bool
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
        models_data[m] = {
            "action": dec.action if dec else "review",
            "effect": dec.effect if dec else targets.verdict,
            "confidence": dec.confidence if dec else assess.confidence,
            "evidence_basis": dec.evidence_basis if dec else assess.evidence_basis,
            "internalized": assess.internalized,
            "reason": dec.reason if dec else assess.reason,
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
            "tokens_delta": dec.tokens_delta if dec else None,
            "latency_delta_ms": dec.latency_delta_ms if dec else None,
            "tasks": tasks_list,
        }
    return {
        "id": report.id,
        "created": report.created,
        "skill": report.skill,
        "skill_sha256": report.skill_sha256,
        "suite_sha256": report.suite_sha256,
        "suite_source": report.suite_source,
        "track": track,
        "purpose": report.purpose,
        "agent": report.agent,
        "models": report.models,
        "status": report.status,
        "expected": report.expected,
        "recorded": report.recorded,
        "has_manual_tasks": has_manual_tasks,
        "has_saved_review": has_saved_review,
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
        try:
            plan, _, _, _ = store._verified(entry.id)
            has_manual = any(t.expect.manual for t in plan.suite.tasks)
            rep = store.report(entry.id, review_in=review_path)
        except ValueError:
            # Fallback without review overlay if review file was stale, or skip corrupted run.
            try:
                plan, _, _, _ = store._verified(entry.id)
                has_manual = any(t.expect.manual for t in plan.suite.tasks)
                rep = store.report(entry.id)
                review_path = None
            except ValueError:
                unreadable += 1
                continue

        run_track = _infer_track(plan)
        pub = _public_run(
            rep,
            track=run_track,
            has_saved_review=review_path is not None,
            has_manual_tasks=has_manual,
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
                    "agent": rep.agent,
                    "has_manual_tasks": has_manual,
                    "has_saved_review": review_path is not None,
                    **mr,
                }

    # Build auto-detected compatible v1 -> v2 comparison pairs sharing suite_sha256.
    compare_candidates: list[dict] = []
    precomputed_compares: list[dict] = []
    for suite_hash, group in by_suite.items():
        if len(group) < 2:
            continue
        # group is newest-first; pair older -> newer runs sharing at least one model.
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
                        cmp_rep = compare_runs(
                            store,
                            older["id"],
                            newer["id"],
                            review_v1=_saved_review_path(store, older["id"]),
                            review_v2=_saved_review_path(store, newer["id"]),
                        )
                        precomputed_compares.append(cmp_rep.model_dump(mode="json"))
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

    pending_blind = sum(
        1
        for r in runs_public
        if r["status"] == "complete" and r["has_manual_tasks"] and not r["has_saved_review"]
    )
    snapshot: dict[str, object] = {
        "version": 1,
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


def _render_workbench_page(snapshot: dict[str, object], *, live: bool) -> str:
    template = files("skillabl8").joinpath("workbench.html").read_text(encoding="utf-8")
    boot = {"live": live, "snapshot": snapshot}
    payload = json.dumps(boot, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    return template.replace("/*SKILLABL8_WORKBENCH_DATA*/", payload)


def export_workbench_html(store: Store, destination: Path, *, limit: int = 200) -> Path:
    """Export a standalone static Skill x Model matrix & leaderboard HTML file."""
    target = destination.expanduser().absolute()
    if target.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Choose an .html or .htm file for the workbench export.")
    snapshot = build_snapshot(store, limit=limit, include_environment=False)
    page = _render_workbench_page(snapshot, live=False)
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

    # Verify round-trip via Store.report and return refreshed snapshot.
    store.report(run_id, review_in=dest)
    return {"saved": True, "run_id": run_id, "snapshot": build_snapshot(store)}


def create_workbench_server(
    store: Store, *, host: str = "127.0.0.1", port: int = 8765
) -> ThreadingHTTPServer:
    """Create a loopback-only ThreadingHTTPServer for the local SkillAbl8 workbench."""
    if host not in _LOOPBACK_HOSTS:
        raise ValueError("Workbench server binds to localhost / 127.0.0.1 only for privacy.")

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

        def _send(self, status: int, content_type: str, body: bytes, *, csp: bool = False) -> None:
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
                    snap = build_snapshot(store, include_environment=True)
                    html = _render_workbench_page(snap, live=True).encode("utf-8")
                    self._send(HTTPStatus.OK, "text/html; charset=utf-8", html, csp=True)
                    return
                if parsed.path == "/api/snapshot":
                    self._send_json(HTTPStatus.OK, build_snapshot(store, include_environment=True))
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
                    cmp_rep = compare_runs(
                        store,
                        from_run,
                        to_run,
                        review_v1=_saved_review_path(store, from_run),
                        review_v2=_saved_review_path(store, to_run),
                    )
                    self._send_json(HTTPStatus.OK, cmp_rep.model_dump(mode="json"))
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
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."}
                )

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            try:
                if parsed.path != "/api/review/apply":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > _MAX_POST_BYTES:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid request body size."})
                    return
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Expected JSON object body.")
                run_id = payload.get("run_id")
                marks = payload.get("marks")
                if not isinstance(run_id, str) or not isinstance(marks, dict):
                    raise ValueError("Expected run_id string and marks object.")
                res = _apply_blind_marks(store, run_id, marks)
                self._send_json(HTTPStatus.OK, res)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."}
                )

    return ThreadingHTTPServer((host, port), _Handler)
