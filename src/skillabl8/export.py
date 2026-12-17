"""Export an offline report from the same verified aggregates as the terminal."""

import json
from importlib.resources import files
from pathlib import Path

from .advice import Reads
from .author import AuthorResult
from .compare import CompareReport
from .store import Report

# Keep this an allowlist. Never send raw answers, errors or machine paths into the page.
_PUBLIC_FIELDS = {
    "id",
    "created",
    "skill",
    "skill_sha256",
    "suite_sha256",
    "agent",
    "models",
    "status",
    "recorded",
    "expected",
    "summaries",
    "metrics",
}
_PUBLIC_DECISION = {
    "action",
    "confidence",
    "evidence_basis",
    "reason",
    "effect",
    "target_delta",
    "tokens_delta",
    "latency_delta_ms",
    "verified_reads",
    "partial_reads",
    "unknown_reads",
    "not_observed_reads",
    "model_delivery",
    "target_pairs",
}
_PUBLIC_UPGRADE = {"from_model", "to_model", "action", "reason", "change"}


def _scores(result: AuthorResult, reads: Reads | None = None) -> dict:
    scores: dict = {
        "baseline": result.scored.baseline_rate,
        "enabled": result.scored.enabled_rate,
        "scored": result.scored.complete_pairs,
        "pending": result.pending_pairs,
        "reviewed": result.reviewed_pairs,
        "judged": result.judged_pairs,
        "incomplete": result.incomplete_pairs,
    }
    if reads and (result.pending_pairs or result.reviewed_pairs or result.judged_pairs):
        scores["reads"] = reads.model_dump(include={"verified", "unknown", "not_observed"})
    return scores


def export_html(report: Report, destination: Path) -> Path:
    target = destination.expanduser().absolute()
    if target.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Choose an .html or .htm file for the report")
    template = files("skillabl8").joinpath("report.html").read_text(encoding="utf-8")
    data = report.model_dump(mode="json", include=_PUBLIC_FIELDS)
    if info := report.benchmark:
        data["benchmark"] = {
            "version": info.version,
            "packs": info.packs,
            "checksum": info.checksum,
            "evaluators": info.evaluators,
            "automatic": info.automatic,
            "qualitative": info.qualitative,
            "visual": info.visual,
            "models": {
                model: {
                    pack: {
                        "targets": _scores(r.targets, r.target_reads),
                        "controls": _scores(r.controls, r.control_reads),
                    }
                    for pack, r in results.items()
                }
                for model, results in report.benchmark_results.items()
            },
        }
    if report.judge:
        data["judge"] = report.judge.model_dump(
            include={
                "status",
                "model",
                "resolved_model",
                "visual_pairs",
                "renderer",
                "overlaps",
                "generator_overlap",
                "scored_pairs",
                "pending_pairs",
                "uncertain_pairs",
                "disagreements",
                "calls",
                "reused_calls",
                "error",
            }
        )
    if report.author_evals:
        data["author"] = {
            "only": report.suite_source == "author",
            "automatic": report.author_evals.automatic,
            "manual": report.author_evals.manual,
            "skipped": report.author_evals.skipped,
            "generators_known": report.author_evals.generators_known,
            "tune": report.author_evals.tune,
            "holdout": report.author_evals.holdout,
            "models": {
                model: {**_scores(r), "overlap": r.generator_overlap}
                for model, r in report.author_results.items()
            },
        }
    if gen := report.generation:
        data["generation"] = {
            "model": gen.generator_model,
            "resolved": gen.resolved_model,
            "seed": gen.seed,
            "oracle": gen.oracle,
            "families": gen.family_count,
            "overlap": [model for model in report.models if gen.overlaps(model)],
            **({"blinded_from": gen.blinded_from} if gen.blinded_from else {}),
        }
    if report.agent != "demo":
        data.update(
            report.model_dump(
                mode="json",
                include={
                    "purpose": True,
                    "decisions": {"__all__": _PUBLIC_DECISION},
                    "upgrade": _PUBLIC_UPGRADE,
                },
            )
        )
    # Script elements are parsed as raw text even with type=application/json.
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    page = template.replace("/*SKILLABL8_DATA*/", payload)
    target.parent.mkdir(exist_ok=True, parents=True)
    try:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(page)
    except FileExistsError as exc:
        raise ValueError(f"{target} already exists. Choose a new report filename.") from exc
    return target


def export_compare_html(report: CompareReport, destination: Path) -> Path:
    """Export an offline v1 -> v2 comparison report using strictly public aggregates."""
    target = destination.expanduser().absolute()
    if target.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Choose an .html or .htm file for the report")
    template = files("skillabl8").joinpath("compare.html").read_text(encoding="utf-8")
    data = report.model_dump(mode="json")
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    page = template.replace("/*SKILLABL8_COMPARE_DATA*/", payload)
    target.parent.mkdir(exist_ok=True, parents=True)
    try:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(page)
    except FileExistsError as exc:
        raise ValueError(f"{target} already exists. Choose a new report filename.") from exc
    return target
