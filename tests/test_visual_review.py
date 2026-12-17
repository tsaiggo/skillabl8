"""Blinded visual review sheet export, HTML gallery isolation, and offline replay."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from test_author_flow import Harness, call, make, run

from skillabl8 import cli, visual
from skillabl8.author_review import visual_review_path

_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
    b"\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FrontendHarness(Harness):
    async def run(self, base, task, model):
        reply = await super().run(base, task, model)
        if reply.answer == "private-good":
            reply.answer = (
                "<!doctype html><html><body><h1>private-good</h1>"
                "<p>Good responsive page</p></body></html>"
            )
        else:
            reply.answer = (
                "<!doctype html><html><body><p>private-wrong</p>"
                "</script><img src=x onerror='alert(1)'></body></html>"
            )
        return reply


def _fake_batch(targets, *, timeout=15):
    results = {}
    for key, (answer, viewports) in targets.items():
        if visual.extract_html(answer) is None:
            results[key] = visual.RenderedDocument("invalid_html")
            continue
        captures = []
        for w, h in viewports:
            png = _TINY_PNG + f"{key}:{w}x{h}".encode()
            captures.append(
                visual.Capture(
                    metrics=visual.ViewportMetrics(
                        width=w,
                        height=h,
                        content_width=w + (40 if "private-wrong" in answer and w == 390 else 0),
                        content_height=h,
                        horizontal_overflow_px=40 if "private-wrong" in answer and w == 390 else 0,
                        clipped_elements=0,
                        overlapping_elements=0,
                        blocked_requests=1 if "private-wrong" in answer else 0,
                        visible_text_chars=24,
                        truncated=False,
                        image_sha256=hashlib.sha256(png).hexdigest(),
                        image_bytes=len(png),
                    ),
                    png=png,
                )
            )
        results[key] = visual.RenderedDocument("rendered", tuple(captures))
    return visual.RenderBatch(renderer="Chrome/159.0-test", results=results)


@pytest.fixture
def frontend_run(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", _FrontendHarness)
    skill, _ = make(tmp_path, description="Design responsive frontend landing pages.")
    item = run("try", skill, "--benchmark", "frontend", "-m", "subject-model", "--run")["skills"][0]
    assert item["status"] == "complete"
    return item["run_id"], skill


def test_visual_review_export_writes_private_gallery_and_replays_offline(
    tmp_path: Path, monkeypatch, frontend_run
) -> None:
    rid, skill = frontend_run
    calls = []

    def spy_render(targets, *, timeout=15):
        calls.append(dict(targets))
        return _fake_batch(targets, timeout=timeout)

    monkeypatch.setattr(visual, "render_targets", spy_render)
    sheet = tmp_path / "review.json"
    gallery = visual_review_path(sheet)

    out_text = call("report", rid, "--review-out", sheet)
    assert len(calls) == 1
    assert len(calls[0]) == 8  # 4 tasks * 2 arms
    assert sheet.is_file() and gallery.is_file()
    assert sheet.stat().st_mode & 0o777 == 0o600
    assert gallery.stat().st_mode & 0o777 == 0o600
    assert str(gallery) in out_text

    form = json.loads(sheet.read_text(encoding="utf-8"))
    assert len(form["pairs"]) == 4
    for pair in form["pairs"]:
        assert pair["modality"] == "visual"
        assert pair["viewports"] == [{"width": 390, "height": 844}, {"width": 1440, "height": 900}]
        assert "model" not in pair and "arm" not in pair

    html = gallery.read_text(encoding="utf-8")
    assert ".innerHTML" not in html
    assert "</script><img src=x onerror='alert(1)'>" not in html
    assert "subject-model" not in html
    assert str(skill) not in html
    match = re.search(r'<script id="data" type="application/json">(.*?)</script>', html)
    assert match
    embedded = json.loads(match[1])
    assert embedded["renderer"] == "Chrome/159.0-test"
    assert embedded["review_filename"] == "review.json"
    assert len(embedded["renders"]) == 4
    sample_render = next(iter(embedded["renders"].values()))
    assert sample_render["A"]["captures"][0]["data_url"].startswith("data:image/png;base64,")

    # Fill out pass/fail and replay completely offline (browser MUST NOT be invoked).
    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("offline")),
    )
    for pair in form["pairs"]:
        for side in ("A", "B"):
            pair[side]["passed"] = "private-good" in pair[side]["answer"]
    sheet.write_text(json.dumps(form), encoding="utf-8")

    graded = run("report", rid, "--review-in", sheet)
    pack = graded["benchmark_results"]["subject-model"]["frontend"]
    assert pack["targets"]["reviewed_pairs"] == 3
    assert pack["targets"]["scored"]["delta"] == 1
    assert pack["controls"]["reviewed_pairs"] == 1
    assert graded["decisions"]["subject-model"]["action"] == "review"
    assert "private-" not in str(graded)

    # Tampering with viewports or modality must fail verification.
    tampered = tmp_path / "tampered.json"
    form["pairs"][0]["viewports"][0]["width"] = 500
    tampered.write_text(json.dumps(form), encoding="utf-8")
    call("report", rid, "--review-in", tampered, code=2)


def test_visual_review_refuses_collisions_and_cleans_up_before_browser(
    tmp_path: Path, monkeypatch, frontend_run
) -> None:
    rid, _ = frontend_run
    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not render")),
    )
    sheet = tmp_path / "existing.json"
    gallery = visual_review_path(sheet)
    gallery.write_text("keep")
    call("report", rid, "--review-out", sheet, code=2)
    assert not sheet.exists() and gallery.read_text() == "keep"

    fresh = tmp_path / "fresh.json"
    call("report", rid, "--review-out", fresh, "--html", visual_review_path(fresh), code=2)
    assert not fresh.exists()
