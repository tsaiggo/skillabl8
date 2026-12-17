"""Multimodal visual judge transport, verdict validation, and end-to-end CLI flow."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_author_flow import Harness, call, make, run
from test_judge_flow import verdict as text_verdict
from test_visual_review import _TINY_PNG, _fake_batch, _FrontendHarness

from skillabl8 import cli, judge_provider, visual
from skillabl8.judge_verdict import reconcile, validate_visual_verdict

KEY = "private-visual-key"
MODEL = "vision-judge"
RESOLVED = MODEL + "-2026-10-03"


def _vp_metrics(width: int, height: int, png: bytes, *, overflow: int = 0) -> dict:
    return visual.ViewportMetrics(
        width=width,
        height=height,
        content_width=width + overflow,
        content_height=height,
        horizontal_overflow_px=overflow,
        clipped_elements=0,
        overlapping_elements=0,
        blocked_requests=0,
        visible_text_chars=42,
        truncated=False,
        image_sha256=hashlib.sha256(png).hexdigest(),
        image_bytes=len(png),
    ).model_dump()


def _visual_payload() -> dict:
    p1, p2 = _TINY_PNG + b"A390", _TINY_PNG + b"A1440"
    p3, p4 = _TINY_PNG + b"B390", _TINY_PNG + b"B1440"
    return {
        "prompt": "Build a landing page. PRIVATE-PROMPT",
        "files": {},
        "criteria": ["Shows event details clearly.", "No horizontal scrolling at either width."],
        "viewports": [{"width": 390, "height": 844}, {"width": 1440, "height": 900}],
        "A": {
            "status": "rendered",
            "viewports": [_vp_metrics(390, 844, p1), _vp_metrics(1440, 900, p2)],
            "images": [p1, p2],
        },
        "B": {
            "status": "rendered",
            "viewports": [_vp_metrics(390, 844, p3, overflow=45), _vp_metrics(1440, 900, p4)],
            "images": [p3, p4],
        },
    }


def _visual_verdict(payload: dict) -> dict:
    out = {}
    for side in ("A", "B"):
        side_data = payload[side]
        rendered = side_data["status"] == "rendered"
        overflow = any(vp["horizontal_overflow_px"] > 0 for vp in side_data["viewports"])
        passed = rendered and not overflow
        out[side] = [
            {
                "index": i,
                "verdict": "pass" if passed else "fail",
                "reason": "private-visual-reason",
                "evidence": (
                    f"{side} 390px and 1440px screenshots verified."
                    if passed
                    else ("" if not rendered else "390px viewport overflows horizontally.")
                ),
            }
            for i in range(1, len(payload["criteria"]) + 1)
        ]
    return out


class _Response(io.BytesIO):
    status = 200

    def read(self, size: int | None = -1) -> bytes:
        assert size == 2**20 + 1
        return super().read(size)


def test_visual_provider_sends_multimodal_pngs_and_never_raw_html(monkeypatch) -> None:
    payload = _visual_payload()
    result = _visual_verdict(payload)
    body = {
        "status": "completed",
        "model": RESOLVED,
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": json.dumps(result)}],
            }
        ],
    }
    monkeypatch.setenv("CODEX_API_KEY", KEY)
    conn = Mock()
    conn.return_value.getresponse.return_value = _Response(json.dumps(body).encode())
    monkeypatch.setattr(judge_provider, "HTTPSConnection", conn)

    encoded = judge_provider.encode_visual_payload(payload)
    assert len(encoded) == 1 and encoded[0]["role"] == "user"
    content = encoded[0]["content"]
    images = [item for item in content if item["type"] == "input_image"]
    assert len(images) == 4
    assert all(img["image_url"].startswith("data:image/png;base64,") for img in images)
    assert all(img["detail"] == "high" for img in images)

    resolved, raw = judge_provider.evaluate_visual(MODEL, payload, timeout=22)
    assert (resolved, raw) == (RESOLVED, result)
    conn.assert_called_once_with("api.openai.com", timeout=22)
    sent = json.loads(conn.return_value.request.call_args.kwargs["body"])
    assert sent["model"] == MODEL and sent["store"] is False
    assert sent["input"] == encoded
    assert "screenshot" in sent["instructions"].lower()
    assert "untrusted" in sent["instructions"].lower()
    assert KEY not in json.dumps(sent)


def test_visual_provider_rejects_bad_images_or_identifying_keys_before_billing(monkeypatch) -> None:
    conn = Mock()
    monkeypatch.setattr(judge_provider, "HTTPSConnection", conn)
    monkeypatch.setenv("CODEX_API_KEY", KEY)

    bad_png = _visual_payload()
    bad_png["A"]["images"] = [b"NOT_A_PNG", bad_png["A"]["images"][1]]
    with pytest.raises(ValueError):
        judge_provider.evaluate_visual(MODEL, bad_png)

    mismatch = _visual_payload()
    mismatch["B"]["images"] = mismatch["B"]["images"][:1]
    with pytest.raises(ValueError):
        judge_provider.evaluate_visual(MODEL, mismatch)

    extra = {**_visual_payload(), "model": "leak"}
    with pytest.raises(ValueError):
        judge_provider.evaluate_visual(MODEL, extra)

    assert not conn.called


def test_visual_verdict_validation_blocks_passing_unrendered_or_contradicting_identical() -> None:
    criteria = ["Shows title.", "Fits 390px and 1440px."]
    passing = [
        {"index": 1, "verdict": "pass", "reason": "Clear title.", "evidence": "Title visible."},
        {"index": 2, "verdict": "pass", "reason": "No overflow.", "evidence": "overflow=0."},
    ]
    failing = [
        {"index": 1, "verdict": "fail", "reason": "No rendered page.", "evidence": ""},
        {"index": 2, "verdict": "fail", "reason": "No screenshots.", "evidence": ""},
    ]
    assert validate_visual_verdict({"A": passing, "B": failing}, criteria, True, False)
    with pytest.raises(ValueError):
        validate_visual_verdict({"A": passing, "B": passing}, criteria, True, False)
    with pytest.raises(ValueError):
        validate_visual_verdict({"A": passing, "B": failing}, criteria, True, True, identical=True)
    forward = validate_visual_verdict({"A": passing, "B": failing}, criteria, True, True)
    reverse = validate_visual_verdict({"A": failing, "B": passing}, criteria, True, True)
    assert reconcile(forward, reverse) == ("scored", (True, False))


def test_visual_judge_cli_flow_resume_and_offline_replay(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", _FrontendHarness)
    skill, _ = make(tmp_path, description="Design responsive frontend landing pages.")
    rid = run("try", skill, "--benchmark", "frontend", "-m", "subject", "--run")["skills"][0][
        "run_id"
    ]

    # Preview must work offline without invoking the browser or API.
    monkeypatch.delenv("CODEX_API_KEY")
    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("preview must not render")),
    )
    preview = run("judge", rid, "-m", "vision-grader")
    assert preview["status"] == "plan"
    assert preview["pairs"] == 4 and preview["visual_pairs"] == 4
    assert preview["planned_calls"] == 8 and preview["calls"] == 0
    assert "screenshot" in call("judge", rid, "-m", "vision-grader").lower()

    # Missing browser fails before making any paid API call.
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    api_calls: list[dict] = []
    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(ValueError("No Chromium browser found")),
    )
    monkeypatch.setattr(
        judge_provider,
        "evaluate_visual",
        lambda model, payload, *, timeout: (
            api_calls.append(payload) or (RESOLVED, _visual_verdict(payload))
        ),
    )
    out = tmp_path / "visual-judge.json"
    call("judge", rid, "-m", "vision-grader", "--run", "-o", out, code=2)
    assert not api_calls and not out.exists()

    # Run with interruption mid-pair (call #2 fails), then resume to completion.
    render_calls = 0

    def spy_render(targets, *, timeout=15):
        nonlocal render_calls
        render_calls += 1
        return _fake_batch(targets, timeout=timeout)

    monkeypatch.setattr(visual, "render_targets", spy_render)

    def flaky_eval(model, payload, *, timeout):
        api_calls.append(payload)
        if len(api_calls) == 2:
            raise ValueError("private-network-blip")
        return RESOLVED, _visual_verdict(payload)

    monkeypatch.setattr(judge_provider, "evaluate_visual", flaky_eval)
    partial_path = tmp_path / "partial.json"
    partial = run("judge", rid, "-m", "vision-grader", "--run", "-o", partial_path, code=1)
    assert partial["status"] == "partial" and partial["error"] == "provider_error"
    assert partial["calls"] == 2 and partial["reused_calls"] == 0
    assert partial["renderer"] == "Chrome/159.0-test" and partial["visual_pairs"] == 4
    assert "data:image/png" not in partial_path.read_text()

    # Verify swapped images between round 1 (AB) and retried round 2 (BA).
    monkeypatch.setattr(
        judge_provider,
        "evaluate_visual",
        lambda model, payload, *, timeout: (
            api_calls.append(payload) or (RESOLVED, _visual_verdict(payload))
        ),
    )
    resumed_path = tmp_path / "complete.json"
    resumed = run(
        "judge",
        rid,
        "-m",
        "vision-grader",
        "--resume",
        partial_path,
        "--run",
        "-o",
        resumed_path,
    )
    assert resumed["status"] == "complete"
    assert resumed["reused_calls"] == 1 and resumed["calls"] == 7
    assert resumed["scored_pairs"] == 4 and resumed["pending_pairs"] == 0
    assert resumed["renderer"] == "Chrome/159.0-test" and resumed["visual_pairs"] == 4
    assert api_calls[0]["A"]["images"] == api_calls[2]["B"]["images"]
    assert api_calls[0]["B"]["images"] == api_calls[2]["A"]["images"]

    # Replay must be 100% offline: no browser and no API key.
    monkeypatch.delenv("CODEX_API_KEY")
    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("replay must be offline")),
    )
    html = tmp_path / "report.html"
    graded = run("report", rid, "--judge-in", resumed_path, "--html", html)
    assert graded["judge"] == resumed
    pack = graded["benchmark_results"]["subject"]["frontend"]
    assert pack["targets"]["judged_pairs"] == 3 and pack["targets"]["scored"]["delta"] == 1
    assert pack["controls"]["judged_pairs"] == 1 and pack["controls"]["scored"]["delta"] == 1
    assert graded["decisions"]["subject"]["action"] == "review"
    page = html.read_text()
    assert "private-" not in str(graded) + page
    assert "Chrome/159.0-test" in page and "visual" in page.lower()


def test_mixed_text_and_visual_judge_routes_each_modality_separately(
    tmp_path: Path, monkeypatch
) -> None:
    class MixedHarness(Harness):
        async def run(self, base, task, model):
            reply = await super().run(base, task, model)
            if task.id.startswith("abl8b-frontend-"):
                if reply.answer == "private-good":
                    reply.answer = "<!doctype html><html><body><h1>private-good</h1></body></html>"
                else:
                    reply.answer = "<!doctype html><html><body><p>private-wrong</p></body></html>"
            return reply

    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", MixedHarness)
    skill, _ = make(tmp_path, description="Rewrite prose. Design responsive landing pages.")
    rid = run("try", skill, "--benchmark", "auto", "-m", "subject", "--run")["skills"][0]["run_id"]

    text_calls, visual_calls = [], []
    monkeypatch.setattr(visual, "render_targets", _fake_batch)
    monkeypatch.setattr(
        judge_provider,
        "evaluate",
        lambda model, payload, *, timeout: (
            text_calls.append(payload) or (RESOLVED, text_verdict(payload))
        ),
    )
    monkeypatch.setattr(
        judge_provider,
        "evaluate_visual",
        lambda model, payload, *, timeout: (
            visual_calls.append(payload) or (RESOLVED, _visual_verdict(payload))
        ),
    )
    out = tmp_path / "mixed-judge.json"
    summary = run("judge", rid, "-m", "grader", "--run", "-o", out)
    assert summary["status"] == "complete"
    assert summary["pairs"] == 12 and summary["visual_pairs"] == 4
    assert len(text_calls) == 16  # 8 writing pairs * 2 orders
    assert len(visual_calls) == 8  # 4 frontend pairs * 2 orders
    assert summary["scored_pairs"] == 12

    monkeypatch.setattr(
        visual,
        "render_targets",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("offline")),
    )
    graded = run("report", rid, "--judge-in", out)
    assert graded["benchmark_results"]["subject"]["writing"]["targets"]["judged_pairs"] == 6
    assert graded["benchmark_results"]["subject"]["frontend"]["targets"]["judged_pairs"] == 3
    assert graded["decisions"]["subject"]["action"] == "review"


def test_unrendered_candidate_can_fail_but_never_pass_and_tampering_is_rejected(
    tmp_path: Path, monkeypatch
) -> None:
    class PartialHtmlHarness(Harness):
        async def run(self, base, task, model):
            reply = await super().run(base, task, model)
            if reply.answer == "private-good":
                reply.answer = "<!doctype html><html><body><h1>Good page</h1></body></html>"
            else:
                reply.answer = "Plain text without any HTML document."
            return reply

    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", PartialHtmlHarness)
    skill, _ = make(tmp_path, description="Design responsive landing pages.")
    rid = run("try", skill, "--benchmark", "frontend", "-m", "subject", "--run")["skills"][0][
        "run_id"
    ]
    monkeypatch.setattr(visual, "render_targets", _fake_batch)

    # Judge hallucinating a pass for the invalid_html side is rejected fail-closed.
    def hallucinating(model, payload, *, timeout):
        return RESOLVED, {
            side: [
                {
                    "index": i,
                    "verdict": "pass",
                    "reason": "Claims pass.",
                    "evidence": "Looks fine.",
                }
                for i in range(1, len(payload["criteria"]) + 1)
            ]
            for side in ("A", "B")
        }

    monkeypatch.setattr(judge_provider, "evaluate_visual", hallucinating)
    bad_out = tmp_path / "hallucinated.json"
    bad = run("judge", rid, "-m", "grader", "--run", "-o", bad_out, code=1)
    assert bad["status"] == "partial" and bad["error"] == "invalid_response"
    assert bad["scored_pairs"] == 0

    # Valid grading fails the unrendered side and passes the rendered side.
    monkeypatch.setattr(
        judge_provider,
        "evaluate_visual",
        lambda model, payload, *, timeout: (RESOLVED, _visual_verdict(payload)),
    )
    good_out = tmp_path / "valid.json"
    done = run("judge", rid, "-m", "grader", "--run", "-o", good_out)
    assert done["status"] == "complete" and done["scored_pairs"] == 4
    graded = run("report", rid, "--judge-in", good_out)
    pack = graded["benchmark_results"]["subject"]["frontend"]
    assert pack["targets"]["scored"]["delta"] == 1
    assert pack["controls"]["scored"]["delta"] == 1

    # Tampering with saved render metadata, renderer, or verdicts fails replay even with a recomputed checksum.
    for mutation in ("drop_renders", "drop_renderer", "flip_unrendered_pass", "bad_viewport"):
        data = json.loads(good_out.read_text())
        pid = data["rounds"][0]["pair_id"]
        if mutation == "drop_renders":
            del data["renders"][pid]
        elif mutation == "drop_renderer":
            del data["renderer"]
        elif mutation == "flip_unrendered_pass":
            unrendered_side = "A" if data["renders"][pid]["A"]["status"] != "rendered" else "B"
            for check in data["rounds"][0]["verdict"][unrendered_side]:
                check["verdict"] = "pass"
                check["evidence"] = "forged"
        else:
            rendered_side = "A" if data["renders"][pid]["A"]["status"] == "rendered" else "B"
            data["renders"][pid][rendered_side]["viewports"][0]["width"] = 777
        del data["checksum"]
        data["checksum"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        tampered = tmp_path / f"{mutation}.json"
        tampered.write_text(json.dumps(data))
        call("report", rid, "--judge-in", tampered, code=2)


def test_visual_pack_never_alters_automatic_decisions_and_blocks_bundled_leaks(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", Harness)
    skill, _ = make(tmp_path, description="Convert CSV to JSON. Design responsive web pages.")
    alone = run("try", skill, "--benchmark", "csv", "-m", "m", "--run")["skills"][0]
    mixed = run("try", skill, "--benchmark", "auto", "-m", "m", "--run")["skills"][0]
    assert mixed["assessments"] == alone["assessments"]
    assert mixed["decisions"]["m"]["action"] == alone["decisions"]["m"]["action"] == "install"
    assert mixed["benchmark_results"]["m"]["frontend"]["targets"]["pending_pairs"] == 3

    # Embedding `benchmarks --show frontend` inside the skill must be blocked before execution.
    leak = skill / "references" / "frontend-copy.txt"
    leak.parent.mkdir(parents=True, exist_ok=True)
    leak.write_text(call("benchmarks", "--show", "frontend", "--json"))
    assert "outside" in call("try", skill, "--benchmark", "frontend", "-m", "m", "--run", code=2)
