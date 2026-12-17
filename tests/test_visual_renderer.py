"""Isolated headless browser rendering for untrusted candidate HTML."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from skillabl8 import visual


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _has_browser() -> bool:
    try:
        visual.find_browser()
    except ValueError:
        return False
    return True


def test_extract_html_accepts_documents_and_single_fences_only() -> None:
    raw = "<!DOCTYPE html><html><body><h1>Fold</h1></body></html>"
    assert visual.extract_html(raw) == raw
    assert visual.extract_html(f"  ```html\n{raw}\n```  ") == raw
    assert visual.extract_html(f"```HTML\n{raw}\n```") == raw
    assert visual.extract_html(f"```\n{raw}\n```") == raw
    assert (
        visual.extract_html("<main><p>Proof pickup</p></main>")
        == "<main><p>Proof pickup</p></main>"
    )
    for bad in (
        "",
        "   \n  ",
        "Just plain text with no markup.",
        "Here is your page:\n```html\n<!doctype html><html><body>Hi</body></html>\n```",
        "<html><body>bad\x00byte</body></html>",
        "a < b and c > d",
    ):
        assert visual.extract_html(bad) is None


def test_find_browser_respects_explicit_env_override(tmp_path: Path, monkeypatch) -> None:
    missing = tmp_path / "missing-chrome"
    monkeypatch.setenv("SKILLABL8_BROWSER", str(missing))
    with pytest.raises(ValueError, match="SKILLABL8_BROWSER"):
        visual.find_browser()

    non_exec = tmp_path / "plain-file"
    non_exec.write_text("not executable")
    non_exec.chmod(0o600)
    monkeypatch.setenv("SKILLABL8_BROWSER", str(non_exec))
    with pytest.raises(ValueError, match="SKILLABL8_BROWSER"):
        visual.find_browser()

    fake = tmp_path / "fake-chrome"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o700)
    monkeypatch.setenv("SKILLABL8_BROWSER", str(fake))
    assert visual.find_browser() == fake.resolve()


def test_find_browser_errors_cleanly_when_no_chromium_is_installed(monkeypatch) -> None:
    monkeypatch.delenv("SKILLABL8_BROWSER", raising=False)
    monkeypatch.setattr(visual.shutil, "which", lambda _name: None)
    monkeypatch.setattr(visual, "_CANDIDATE_PATHS", ())
    with pytest.raises(ValueError, match="SKILLABL8_BROWSER"):
        visual.find_browser()


@pytest.mark.skipif(not _has_browser(), reason="Requires a local Chromium-family browser")
def test_real_browser_renders_two_viewports_blocks_scripts_and_network() -> None:
    good = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, sans-serif; background: #fbf8f1; color: #14213d; padding: 24px; }
  main { max-width: 960px; margin: 0 auto; }
  .cta { display: inline-block; padding: 12px 20px; background: #14213d; color: #fff; border-radius: 6px; }
</style>
</head>
<body>
  <main>
    <h1>Fold Paper Workshop</h1>
    <p>12 October, 10 am to noon at Pier Studio. Fold a small paper boat.</p>
    <button class="cta">Reserve a seat</button>
  </main>
</body>
</html>"""

    hostile = """<!doctype html>
<html>
<head>
<link rel="stylesheet" href="https://example.invalid/remote.css">
<style>
  body { margin: 0; font-family: system-ui, sans-serif; }
  .wide { width: 820px; height: 60px; background: #eee; }
  .clip { width: 80px; overflow: hidden; white-space: nowrap; }
  .stack { position: relative; height: 80px; }
  .a, .b { position: absolute; top: 0; left: 0; width: 200px; height: 40px; }
</style>
</head>
<body>
  <div class="wide">Wide fixed block</div>
  <div class="clip">This line is intentionally much wider than eighty pixels so it clips</div>
  <div class="stack"><p class="a">First overlapping line</p><p class="b">Second overlapping line</p></div>
  <img src="https://example.invalid/pixel.png" alt="blocked">
  <script>document.body.innerHTML = "SCRIPT_EXECUTED";</script>
</body>
</html>"""

    tall = (
        """<!doctype html><html><body style="margin:0;height:12000px;"><p>Top</p></body></html>"""
    )
    huge = "<!doctype html><html><body>" + ("x" * (visual.MAX_HTML_BYTES + 100)) + "</body></html>"

    batch = visual.render_documents(
        {
            "good": good,
            "hostile": hostile,
            "tall": tall,
            "plain": "Not an HTML document at all.",
            "huge": huge,
        },
        viewports=((390, 844), (1440, 900)),
    )
    assert batch.renderer and "/" in batch.renderer

    r_good = batch.results["good"]
    assert r_good.status == "rendered"
    assert len(r_good.captures) == 2
    assert r_good.captures[0].metrics.width == 390
    assert r_good.captures[1].metrics.width == 1440
    for cap in r_good.captures:
        w, h = _png_size(cap.png)
        assert w == cap.metrics.width
        assert h >= cap.metrics.height
        assert cap.metrics.horizontal_overflow_px == 0
        assert cap.metrics.blocked_requests == 0
        assert cap.metrics.clipped_elements == 0
        assert cap.metrics.overlapping_elements == 0
        assert cap.metrics.visible_text_chars > 40
        assert cap.metrics.truncated is False

    r_hostile = batch.results["hostile"]
    assert r_hostile.status == "rendered"
    mobile, desktop = r_hostile.captures[0].metrics, r_hostile.captures[1].metrics
    assert mobile.horizontal_overflow_px >= 400
    assert desktop.horizontal_overflow_px == 0
    assert mobile.blocked_requests >= 2
    assert mobile.clipped_elements >= 1
    assert mobile.overlapping_elements >= 1
    assert mobile.visible_text_chars > 30  # Script did not wipe the body to SCRIPT_EXECUTED.

    r_tall = batch.results["tall"]
    assert r_tall.status == "rendered"
    assert r_tall.captures[0].metrics.truncated is True
    assert _png_size(r_tall.captures[0].png)[1] == visual.MAX_CAPTURE_HEIGHT

    assert batch.results["plain"].status == "invalid_html"
    assert batch.results["plain"].captures == ()
    assert batch.results["huge"].status == "too_large"
    assert batch.results["huge"].captures == ()


@pytest.mark.skipif(not _has_browser(), reason="Requires a local Chromium-family browser")
def test_loopback_websocket_cdp_transport_renders_real_pngs() -> None:
    html = (
        "<!doctype html><html><body style='margin:0;padding:16px;font-family:system-ui'>"
        "<h1>Loopback CDP</h1><p>Works on Windows and POSIX.</p>"
        "<img src='https://example.invalid/blocked.png'></body></html>"
    )
    browser = visual.find_browser()
    with visual._BrowserSession(browser, transport="loopback") as session:
        assert session.renderer and "/" in session.renderer
        doc = session.render_html(html, ((390, 844), (1440, 900)))
    assert doc.status == "rendered" and len(doc.captures) == 2
    assert _png_size(doc.captures[0].png)[0] == 390
    assert _png_size(doc.captures[1].png)[0] == 1440
    assert doc.captures[0].metrics.blocked_requests >= 1
    assert doc.captures[0].metrics.horizontal_overflow_px == 0
