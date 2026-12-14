"""Export an offline report from the same verified aggregates as the terminal."""

import json
from importlib.resources import files
from pathlib import Path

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
    "reason",
    "effect",
    "target_delta",
    "tokens_delta",
    "latency_delta_ms",
    "verified_reads",
    "unknown_reads",
    "not_observed_reads",
    "model_delivery",
    "target_pairs",
}
_PUBLIC_UPGRADE = {"from_model", "to_model", "action", "reason", "change"}


def export_html(report: Report, destination: Path) -> Path:
    target = destination.expanduser().absolute()
    if target.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Choose an .html or .htm file for the report")
    template = files("skillabl8").joinpath("report.html").read_text(encoding="utf-8")
    data = report.model_dump(mode="json", include=_PUBLIC_FIELDS)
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
