"""Isolated, network-blocked headless Chromium rendering for visual review."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final, Literal
from urllib.parse import urlparse

from pydantic import Field

from .suite import Fingerprint, StrictModel

try:
    import resource as _resource
except ImportError:  # Windows
    _resource = None  # type: ignore[assignment]

MAX_HTML_BYTES: Final[int] = 512 * 1024
MAX_CAPTURE_HEIGHT: Final[int] = 3600
MAX_PNG_BYTES: Final[int] = 2 * 1024 * 1024
DEFAULT_TIMEOUT: Final[int] = 15
DEFAULT_VIEWPORTS: Final[tuple[tuple[int, int], ...]] = ((390, 844), (1440, 900))
PNG_SIGNATURE: Final[bytes] = b"\x89PNG\r\n\x1a\n"

type RenderStatus = Literal["rendered", "invalid_html", "too_large", "render_failed"]

_FENCE = re.compile(r"\A```(?:html?)?[ \t]*\r?\n(.*?)\r?\n```\Z", re.I | re.S)
_HTML_TAG = re.compile(
    r"<!doctype\s+html\b|<(?:/?)(?:html|head|body|main|section|article|header|footer|"
    r"nav|aside|div|p|h[1-6]|table|ul|ol|form|svg|style)\b",
    re.I,
)
_BLOCKED_URLS: Final[list[str]] = [
    "http://*",
    "https://*",
    "ws://*",
    "wss://*",
    "file://*",
    "ftp://*",
    "chrome://*",
    "chrome-extension://*",
]
_CANDIDATE_BINS: Final[tuple[str, ...]] = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "brave-browser",
)
_CANDIDATE_PATHS: Final[tuple[str, ...]] = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
_WS_GUID: Final[bytes] = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_DEVTOOLS_WS_RE = re.compile(r"DevTools listening on (ws://127\.0\.0\.1:\d+/devtools/browser/\S+)")

# Trusted measurement expression run via CDP while candidate page scripts stay disabled.
_INSPECT_JS: Final[str] = r"""(() => {
  const doc = document.documentElement;
  const body = document.body;
  const vpW = window.innerWidth || doc.clientWidth || 0;
  const vpH = window.innerHeight || doc.clientHeight || 0;
  const contentW = Math.ceil(Math.max(
    doc ? doc.scrollWidth : 0,
    body ? body.scrollWidth : 0,
    doc ? doc.getBoundingClientRect().width : 0
  ));
  const contentH = Math.ceil(Math.max(
    doc ? doc.scrollHeight : 0,
    body ? body.scrollHeight : 0,
    body ? body.getBoundingClientRect().bottom : 0
  ));
  const rawText = (body && typeof body.innerText === "string") ? body.innerText : "";
  const visibleTextChars = rawText.replace(/\s+/g, "").length;

  const isVisible = (el, style) => {
    if (!style || style.display === "none" || style.visibility === "hidden") return false;
    if (parseFloat(style.opacity || "1") <= 0.01) return false;
    const rect = el.getBoundingClientRect();
    return rect.width >= 1 && rect.height >= 1;
  };

  let clipped = 0;
  const boxes = [];
  const all = body ? body.querySelectorAll("*") : [];
  const limit = Math.min(all.length, 400);
  for (let i = 0; i < limit; i++) {
    const el = all[i];
    const tag = el.tagName;
    if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "META" || tag === "LINK") {
      continue;
    }
    const style = window.getComputedStyle(el);
    if (!isVisible(el, style)) continue;
    const rect = el.getBoundingClientRect();
    const ox = style.overflowX;
    const oy = style.overflowY;
    const hasOwnText = Array.from(el.childNodes).some(
      (n) => n.nodeType === 3 && n.textContent && n.textContent.trim().length > 0
    );
    const interactive = tag === "BUTTON" || tag === "A" || tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";
    if (
      ((ox === "hidden" || ox === "clip") && el.scrollWidth > el.clientWidth + 2) ||
      ((oy === "hidden" || oy === "clip") && el.scrollHeight > el.clientHeight + 2) ||
      ((hasOwnText || interactive) && (rect.right > vpW + 2 || rect.left < -2))
    ) {
      clipped++;
    }
    if ((hasOwnText || interactive) && el.closest("svg") === null) {
      boxes.push({ el, rect });
    }
  }

  let overlaps = 0;
  const boxLimit = Math.min(boxes.length, 160);
  for (let i = 0; i < boxLimit; i++) {
    const a = boxes[i];
    for (let j = i + 1; j < boxLimit; j++) {
      const b = boxes[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const x1 = Math.max(a.rect.left, b.rect.left);
      const y1 = Math.max(a.rect.top, b.rect.top);
      const x2 = Math.min(a.rect.right, b.rect.right);
      const y2 = Math.min(a.rect.bottom, b.rect.bottom);
      if (x2 <= x1 + 1 || y2 <= y1 + 1) continue;
      const inter = (x2 - x1) * (y2 - y1);
      const areaA = a.rect.width * a.rect.height;
      const areaB = b.rect.width * b.rect.height;
      const smaller = Math.min(areaA, areaB);
      if (inter > 16 && smaller > 0 && inter / smaller > 0.15) {
        overlaps++;
      }
    }
  }

  return JSON.stringify({
    content_width: Math.max(0, contentW),
    content_height: Math.max(0, contentH),
    horizontal_overflow_px: Math.max(0, contentW - vpW),
    clipped_elements: clipped,
    overlapping_elements: overlaps,
    visible_text_chars: visibleTextChars,
  });
})()"""


class ViewportMetrics(StrictModel):
    """Objective per-viewport render diagnostics derived from Chromium."""

    width: int = Field(ge=100, le=4096)
    height: int = Field(ge=100, le=4096)
    content_width: int = Field(ge=0)
    content_height: int = Field(ge=0)
    horizontal_overflow_px: int = Field(ge=0)
    clipped_elements: int = Field(ge=0)
    overlapping_elements: int = Field(ge=0)
    blocked_requests: int = Field(ge=0)
    visible_text_chars: int = Field(ge=0)
    truncated: bool
    image_sha256: Fingerprint
    image_bytes: int = Field(ge=1, le=MAX_PNG_BYTES)


class SideRenderRecord(StrictModel):
    """Compact non-image render metadata saved inside private judge records."""

    status: RenderStatus
    viewports: list[ViewportMetrics] = Field(default_factory=list)


class PairRenderRecord(StrictModel):
    A: SideRenderRecord
    B: SideRenderRecord


@dataclass(frozen=True, slots=True)
class Capture:
    metrics: ViewportMetrics
    png: bytes


@dataclass(frozen=True, slots=True)
class RenderedDocument:
    status: RenderStatus
    captures: tuple[Capture, ...] = ()

    def record(self) -> SideRenderRecord:
        return SideRenderRecord(status=self.status, viewports=[c.metrics for c in self.captures])

    def signature(self) -> tuple:
        return (
            self.status,
            tuple(
                (
                    c.metrics.width,
                    c.metrics.height,
                    c.metrics.image_sha256,
                    c.metrics.horizontal_overflow_px,
                    c.metrics.clipped_elements,
                    c.metrics.overlapping_elements,
                    c.metrics.blocked_requests,
                    c.metrics.visible_text_chars,
                    c.metrics.truncated,
                )
                for c in self.captures
            ),
        )


@dataclass(frozen=True, slots=True)
class RenderBatch:
    renderer: str
    results: dict[str, RenderedDocument]


def extract_html(answer: str) -> str | None:
    """Return a candidate HTML document or None when the answer is not HTML."""
    if not isinstance(answer, str) or "\x00" in answer:
        return None
    text = answer.strip()
    if not text:
        return None
    if match := _FENCE.fullmatch(text):
        text = match[1].strip()
    if not text.startswith("<") or not text.endswith(">"):
        return None
    if not _HTML_TAG.search(text):
        return None
    return text


def _is_executable_file(path: Path) -> bool:
    try:
        info = path.stat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and os.access(path, os.X_OK)


def find_browser() -> Path:
    """Locate a local Chromium-family executable without downloading binaries."""
    override = os.environ.get("SKILLABL8_BROWSER", "").strip()
    if override:
        path = Path(override).expanduser()
        if not _is_executable_file(path):
            raise ValueError(
                "SKILLABL8_BROWSER must point to an executable Chromium or Chrome binary."
            )
        return path.resolve()
    for name in _CANDIDATE_BINS:
        if found := shutil.which(name):
            path = Path(found)
            if _is_executable_file(path):
                return path.resolve()
    for candidate in _CANDIDATE_PATHS:
        path = Path(candidate)
        if _is_executable_file(path):
            return path.resolve()
    raise ValueError(
        "No Chromium browser found for visual rendering. "
        "Install Chrome/Chromium or set SKILLABL8_BROWSER."
    )


def _close_extra_fds(keep_below: int) -> None:
    """Close inherited file descriptors above keep_below without hanging on huge RLIMIT_NOFILE."""
    for fd_dir in ("/dev/fd", "/proc/self/fd"):
        if os.path.isdir(fd_dir):
            try:
                entries = os.listdir(fd_dir)
            except OSError:
                break
            for name in entries:
                if name.isdigit():
                    fd = int(name)
                    if fd >= keep_below:
                        with suppress(OSError):
                            os.close(fd)
            return
    if _resource is None:
        return
    soft, _ = _resource.getrlimit(_resource.RLIMIT_NOFILE)
    cap = 4096 if soft == _resource.RLIM_INFINITY else min(int(soft), 4096)
    os.closerange(keep_below, cap)


def _ws_encode_frame(opcode: int, payload: bytes) -> bytes:
    """Encode one RFC 6455 masked client frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    mask = os.urandom(4)
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return bytes(header) + masked


class _LoopbackWebSocket:
    """Minimal stdlib RFC 6455 text client restricted strictly to 127.0.0.1 CDP endpoints."""

    def __init__(self, ws_url: str, deadline: float) -> None:
        parsed = urlparse(ws_url)
        if parsed.scheme != "ws" or parsed.hostname != "127.0.0.1" or not parsed.port:
            raise RuntimeError("Refusing non-loopback DevTools endpoint.")
        remaining = max(0.5, deadline - time.monotonic())
        self._sock = socket.create_connection(("127.0.0.1", parsed.port), timeout=remaining)
        self._buf = bytearray()
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path or "/"
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{parsed.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._sock.sendall(handshake)
        while b"\r\n\r\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise RuntimeError("DevTools WebSocket closed during handshake.")
            self._buf.extend(chunk)
        idx = self._buf.index(b"\r\n\r\n")
        head = bytes(self._buf[:idx]).decode("latin-1")
        del self._buf[: idx + 4]
        expected_accept = base64.b64encode(
            hashlib.sha1(key.encode("ascii") + _WS_GUID).digest()
        ).decode("ascii")
        if " 101 " not in head.splitlines()[0] or expected_accept not in head:
            raise RuntimeError("DevTools WebSocket handshake rejected.")

    def close(self) -> None:
        with suppress(OSError):
            self._sock.close()

    def send_text(self, text: str) -> None:
        self._sock.sendall(_ws_encode_frame(0x1, text.encode("utf-8")))

    def _read_exact(self, n: int, deadline: float) -> bytes | None:
        while len(self._buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(65536)
            except TimeoutError:
                return None
            if not chunk:
                raise RuntimeError("Headless browser WebSocket closed unexpectedly.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def recv_text(self, deadline: float) -> str | None:
        fragments: list[bytes] = []
        while True:
            head = self._read_exact(2, deadline)
            if head is None:
                return None
            b0, b1 = head[0], head[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                ext = self._read_exact(2, deadline)
                if ext is None:
                    return None
                length = struct.unpack("!H", ext)[0]
            elif length == 127:
                ext = self._read_exact(8, deadline)
                if ext is None:
                    return None
                length = struct.unpack("!Q", ext)[0]
            mask = self._read_exact(4, deadline) if masked else b""
            if mask is None:
                return None
            data = self._read_exact(length, deadline) if length else b""
            if data is None:
                return None
            if masked:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                raise RuntimeError("Headless browser closed the DevTools connection.")
            if opcode == 0x9:
                self._sock.sendall(_ws_encode_frame(0xA, data))
                continue
            if opcode == 0xA:
                continue
            fragments.append(data)
            if fin:
                return b"".join(fragments).decode("utf-8")


class _BrowserSession:
    """Single headless Chromium instance via POSIX CDP pipe or Windows loopback WebSocket."""

    def __init__(
        self,
        browser: Path,
        timeout: int = DEFAULT_TIMEOUT,
        *,
        transport: Literal["auto", "pipe", "loopback"] = "auto",
    ) -> None:
        self.browser = browser
        self.timeout = timeout
        self.transport: Literal["pipe", "loopback"] = (
            ("pipe" if os.name == "posix" else "loopback") if transport == "auto" else transport
        )
        if self.transport == "pipe" and os.name != "posix":
            raise ValueError("Pipe CDP transport requires POSIX; use loopback on Windows.")
        self._tmpdir = TemporaryDirectory(prefix="skillabl8-visual-")
        self._proc: subprocess.Popen[bytes] | None = None
        self._w_fd: int | None = None
        self._r_fd: int | None = None
        self._ws: _LoopbackWebSocket | None = None
        self._buf = bytearray()
        self._next_id = 0
        self.renderer = "Chromium"

    def _base_flags(self, profile: Path) -> list[str]:
        rules = (
            "MAP * ~NOTFOUND" if self.transport == "pipe" else "MAP * ~NOTFOUND,EXCLUDE 127.0.0.1"
        )
        return [
            str(self.browser),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-component-update",
            "--disable-default-apps",
            "--mute-audio",
            "--hide-scrollbars",
            "--force-color-profile=srgb",
            f"--host-resolver-rules={rules}",
            "--proxy-server=http://127.0.0.1:0",
            f"--user-data-dir={profile}",
        ]

    def _start_pipe(self, profile: Path) -> None:
        r_in, w_in = os.pipe()
        r_out, w_out = os.pipe()

        def preexec() -> None:
            os.setsid()
            t_in = os.dup(r_in)
            t_out = os.dup(w_out)
            os.dup2(t_in, 3)
            os.dup2(t_out, 4)
            os.set_inheritable(3, True)
            os.set_inheritable(4, True)
            os.close(t_in)
            os.close(t_out)
            _close_extra_fds(5)

        cmd = [*self._base_flags(profile), "--remote-debugging-pipe", "about:blank"]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=False,
                preexec_fn=preexec,
            )
        finally:
            os.close(r_in)
            os.close(w_out)
        self._w_fd = w_in
        self._r_fd = r_out

    def _start_loopback(self, profile: Path, deadline: float) -> None:
        cmd = [
            *self._base_flags(profile),
            "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1",
            "about:blank",
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=os.name == "posix",
        )
        assert self._proc.stderr is not None
        ws_url: str | None = None
        err_fd = self._proc.stderr.fileno()
        buf = bytearray()
        while time.monotonic() < deadline:
            if os.name == "posix":
                remaining = max(0.05, deadline - time.monotonic())
                ready, _, _ = select.select([err_fd], [], [], remaining)
                if not ready:
                    continue
                chunk = os.read(err_fd, 4096)
            else:
                chunk = self._proc.stderr.readline()
            if not chunk:
                break
            buf.extend(chunk)
            text = buf.decode("utf-8", errors="replace")
            if match := _DEVTOOLS_WS_RE.search(text):
                ws_url = match[1]
                break
        if ws_url is None:
            raise RuntimeError("Headless browser did not expose a local DevTools endpoint.")
        self._ws = _LoopbackWebSocket(ws_url, deadline)

    def __enter__(self) -> _BrowserSession:
        profile = Path(self._tmpdir.name) / "profile"
        profile.mkdir(mode=0o700)
        deadline = time.monotonic() + self.timeout
        try:
            if self.transport == "pipe":
                self._start_pipe(profile)
            else:
                self._start_loopback(profile, deadline)
            info = self._call("Browser.getVersion", deadline=deadline)
            product = info.get("product")
            if isinstance(product, str) and product.strip():
                self.renderer = product.strip()[:128]
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._ws is not None:
            self._ws.close()
            self._ws = None
        for fd in (self._w_fd, self._r_fd):
            if fd is not None:
                with suppress(OSError):
                    os.close(fd)
        self._w_fd = None
        self._r_fd = None
        if self._proc is not None:
            if self._proc.stderr is not None:
                with suppress(OSError):
                    self._proc.stderr.close()
            if self._proc.poll() is None:
                with suppress(ProcessLookupError, OSError):
                    if os.name == "posix":
                        os.killpg(self._proc.pid, signal.SIGKILL)
                    else:
                        self._proc.kill()
            with suppress(OSError, subprocess.SubprocessError):
                self._proc.wait(timeout=5)
            self._proc = None
        with suppress(OSError):
            self._tmpdir.cleanup()

    def _send(self, method: str, params: dict | None = None, session_id: str | None = None) -> int:
        self._next_id += 1
        req: dict[str, object] = {"id": self._next_id, "method": method}
        if params is not None:
            req["params"] = params
        if session_id is not None:
            req["sessionId"] = session_id
        encoded = json.dumps(req, separators=(",", ":"))
        if self._ws is not None:
            self._ws.send_text(encoded)
            return self._next_id
        assert self._w_fd is not None
        payload = encoded.encode("utf-8") + b"\x00"
        view = memoryview(payload)
        while view:
            written = os.write(self._w_fd, view)
            if written <= 0:
                raise RuntimeError("Headless browser pipe closed unexpectedly.")
            view = view[written:]
        return self._next_id

    def _read_message(self, deadline: float) -> dict | None:
        if self._ws is not None:
            text = self._ws.recv_text(deadline)
            if text is None:
                return None
            msg = json.loads(text)
            if not isinstance(msg, dict):
                raise RuntimeError("Malformed response from headless browser.")
            return msg
        assert self._r_fd is not None
        while b"\x00" not in self._buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([self._r_fd], [], [], remaining)
            if not ready:
                return None
            chunk = os.read(self._r_fd, 65536)
            if not chunk:
                raise RuntimeError("Headless browser exited during rendering.")
            self._buf.extend(chunk)
        idx = self._buf.index(0)
        raw = bytes(self._buf[:idx])
        del self._buf[: idx + 1]
        msg = json.loads(raw.decode("utf-8"))
        if not isinstance(msg, dict):
            raise RuntimeError("Malformed response from headless browser.")
        return msg

    def _handle_event(
        self, msg: dict, session_id: str | None, blocked: set[str], deadline: float
    ) -> None:
        if session_id is not None and msg.get("sessionId") != session_id:
            return
        method = msg.get("method")
        params = msg.get("params")
        if not isinstance(params, dict):
            return
        if method == "Fetch.requestPaused":
            req_id = params.get("requestId")
            request = params.get("request")
            url = request.get("url", "") if isinstance(request, dict) else ""
            net_id = params.get("networkId") or req_id
            if isinstance(req_id, str):
                if isinstance(url, str) and url.lower().startswith(("about:", "data:")):
                    self._send("Fetch.continueRequest", {"requestId": req_id}, session_id)
                else:
                    if isinstance(net_id, str):
                        blocked.add(net_id)
                    self._send(
                        "Fetch.failRequest",
                        {"requestId": req_id, "errorReason": "BlockedByClient"},
                        session_id,
                    )
        elif method == "Network.loadingFailed":
            if params.get("blockedReason") == "inspector":
                req_id = params.get("requestId")
                if isinstance(req_id, str):
                    blocked.add(req_id)

    def _call(
        self,
        method: str,
        params: dict | None = None,
        *,
        session_id: str | None = None,
        blocked: set[str] | None = None,
        deadline: float,
    ) -> dict:
        target = self._send(method, params, session_id)
        sink = blocked if blocked is not None else set()
        while True:
            msg = self._read_message(deadline)
            if msg is None:
                raise TimeoutError("Headless browser timed out while rendering.")
            if msg.get("id") == target:
                if "error" in msg:
                    raise RuntimeError("Headless browser rejected a rendering command.")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}
            if "method" in msg:
                self._handle_event(msg, session_id, sink, deadline)

    def _drain_events(self, session_id: str, blocked: set[str], duration: float) -> None:
        end = time.monotonic() + duration
        while True:
            msg = self._read_message(end)
            if msg is None:
                return
            if "method" in msg:
                self._handle_event(msg, session_id, blocked, end)

    def render_html(self, html: str, viewports: Sequence[tuple[int, int]]) -> RenderedDocument:
        deadline = time.monotonic() + self.timeout
        ctx = self._call(
            "Target.createBrowserContext", {"disposeOnDetach": True}, deadline=deadline
        )
        ctx_id = ctx["browserContextId"]
        try:
            created = self._call(
                "Target.createTarget",
                {"url": "about:blank", "browserContextId": ctx_id},
                deadline=deadline,
            )
            target_id = created["targetId"]
            attached = self._call(
                "Target.attachToTarget",
                {"targetId": target_id, "flatten": True},
                deadline=deadline,
            )
            sid = attached["sessionId"]
            self._call("Page.enable", session_id=sid, deadline=deadline)
            self._call("Network.enable", session_id=sid, deadline=deadline)
            self._call(
                "Network.setBlockedURLs", {"urls": _BLOCKED_URLS}, session_id=sid, deadline=deadline
            )
            self._call(
                "Fetch.enable",
                {"patterns": [{"urlPattern": "*"}]},
                session_id=sid,
                deadline=deadline,
            )
            self._call(
                "Emulation.setScriptExecutionDisabled",
                {"value": True},
                session_id=sid,
                deadline=deadline,
            )
            self._call(
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
                session_id=sid,
                deadline=deadline,
            )
            tree = self._call("Page.getFrameTree", session_id=sid, deadline=deadline)
            frame_id = tree["frameTree"]["frame"]["id"]

            captures: list[Capture] = []
            for vp_w, vp_h in viewports:
                blocked: set[str] = set()
                self._call(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": vp_w, "height": vp_h, "deviceScaleFactor": 1, "mobile": False},
                    session_id=sid,
                    blocked=blocked,
                    deadline=deadline,
                )
                self._call(
                    "Page.setDocumentContent",
                    {"frameId": frame_id, "html": html},
                    session_id=sid,
                    blocked=blocked,
                    deadline=deadline,
                )
                self._drain_events(sid, blocked, 0.05)
                evaluated = self._call(
                    "Runtime.evaluate",
                    {"expression": _INSPECT_JS, "returnByValue": True},
                    session_id=sid,
                    blocked=blocked,
                    deadline=deadline,
                )
                raw_value = evaluated.get("result", {}).get("value")
                if not isinstance(raw_value, str):
                    return RenderedDocument("render_failed")
                measured = json.loads(raw_value)
                content_h = max(0, int(measured["content_height"]))
                truncated = content_h > MAX_CAPTURE_HEIGHT
                capture_h = max(vp_h, min(math.ceil(content_h), MAX_CAPTURE_HEIGHT))
                shot = self._call(
                    "Page.captureScreenshot",
                    {
                        "format": "png",
                        "captureBeyondViewport": True,
                        "clip": {
                            "x": 0,
                            "y": 0,
                            "width": vp_w,
                            "height": capture_h,
                            "scale": 1,
                        },
                    },
                    session_id=sid,
                    blocked=blocked,
                    deadline=deadline,
                )
                png = base64.b64decode(shot["data"])
                if not png.startswith(PNG_SIGNATURE) or len(png) > MAX_PNG_BYTES:
                    return RenderedDocument("render_failed")
                metrics = ViewportMetrics(
                    width=vp_w,
                    height=vp_h,
                    content_width=max(0, int(measured["content_width"])),
                    content_height=content_h,
                    horizontal_overflow_px=max(0, int(measured["horizontal_overflow_px"])),
                    clipped_elements=max(0, int(measured["clipped_elements"])),
                    overlapping_elements=max(0, int(measured["overlapping_elements"])),
                    blocked_requests=len(blocked),
                    visible_text_chars=max(0, int(measured["visible_text_chars"])),
                    truncated=truncated,
                    image_sha256=hashlib.sha256(png).hexdigest(),
                    image_bytes=len(png),
                )
                captures.append(Capture(metrics=metrics, png=png))
            return RenderedDocument("rendered", tuple(captures))
        finally:
            with suppress(Exception):
                self._call(
                    "Target.disposeBrowserContext",
                    {"browserContextId": ctx_id},
                    deadline=time.monotonic() + 3,
                )


def render_targets(
    targets: Mapping[str, tuple[str, Sequence[tuple[int, int]]]],
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> RenderBatch:
    """Render untrusted HTML answers with per-item viewports in one isolated browser session."""
    browser = find_browser()
    results: dict[str, RenderedDocument] = {}
    parsed: dict[str, tuple[str, tuple[tuple[int, int], ...]]] = {}
    for key, (answer, viewports) in targets.items():
        vps = tuple(viewports)
        if not vps:
            raise ValueError("Visual rendering requires at least one viewport.")
        html = extract_html(answer)
        if html is None:
            results[key] = RenderedDocument("invalid_html")
        elif len(html.encode("utf-8")) > MAX_HTML_BYTES:
            results[key] = RenderedDocument("too_large")
        else:
            parsed[key] = (html, vps)
    with _BrowserSession(browser, timeout=timeout) as session:
        for key, (html, vps) in parsed.items():
            try:
                results[key] = session.render_html(html, vps)
            except (TimeoutError, RuntimeError, ValueError):
                if session._proc is None or session._proc.poll() is not None:
                    raise
                results[key] = RenderedDocument("render_failed")
        return RenderBatch(renderer=session.renderer, results=results)


def render_documents(
    documents: Mapping[str, str],
    *,
    viewports: Sequence[tuple[int, int]] = DEFAULT_VIEWPORTS,
    timeout: int = DEFAULT_TIMEOUT,
) -> RenderBatch:
    """Render untrusted HTML answers in one isolated headless Chromium session."""
    if not viewports:
        raise ValueError("Visual rendering requires at least one viewport.")
    return render_targets({k: (v, viewports) for k, v in documents.items()}, timeout=timeout)
