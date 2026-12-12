"""A local, read-only dashboard: the device library, workspace notes and a capture timeline.

`harald dashboard [capture]` serves one page from this machine to this machine. It
only reads: the library (`devices/`), the notes under `harald-work/` and, when given,
one capture file. With no capture the timeline shows built-in demo data, marked as
such. Nothing here opens a bluetooth connection.

How the page stays private:

- the server binds to 127.0.0.1 only, on a port the system picks unless told otherwise;
- every url sits under a random token made at start, so another local user or page
  cannot guess it;
- the `Host` header has to name this server, which stops dns rebinding;
- only GET and HEAD exist, and the paths are a fixed table: no path from a request
  ever reaches the filesystem, so there is nothing to browse;
- the page loads nothing from the network (the content security policy forbids it),
  and the server sends nothing anywhere.

What it leaves out: library keys are never sent to the page (only whether an entry has
one), device addresses in notes and protocols lose their device half, long hex runs
that look like keys are masked, and the capture is named by its file name, not its
path.
"""

from __future__ import annotations

import hmac
import json
import random
import re
import secrets
import sys
import webbrowser
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any

from harald import __version__, library, workspace
from harald.capture.att import sig_uuid
from harald.capture.rfcomm import RfcommEvent
from harald.capture.timeline import build_timeline
from harald.errors import HaraldError

HOST = "127.0.0.1"
MAX_EVENTS = 20_000  # what the page gets; the rest is counted, not sent
MAX_VALUE_BYTES = 1024  # per event; `len` still carries the real length
MAX_TEXT_BYTES = 256 * 1024  # per notes.md or protocol.md
MAX_NOTE_ENTRIES = 500  # per workspace, newest kept

# served path under the token -> (file in harald/web, content type)
_ASSETS: dict[str, tuple[str, str]] = {
    "": ("index.html", "text/html; charset=utf-8"),
    "app.css": ("app.css", "text/css; charset=utf-8"),
    "app.js": ("app.js", "text/javascript; charset=utf-8"),
}
_DATA_PATH = "api/data"

_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
_HEADERS = {
    "Content-Security-Policy": _CSP,
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",  # the token never leaves in a referer
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}

_MAC = re.compile(
    r"\b((?:[0-9A-Fa-f]{2}[:-]){3})(?:[0-9A-Fa-f]{2}[:-]){2}[0-9A-Fa-f]{2}\b"
)
_LONG_HEX = re.compile(r"(?<![0-9A-Fa-f-])[0-9A-Fa-f]{32,}(?![0-9A-Fa-f-])")
_NOTE_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2}T[0-9:.+\-Z]+)\s*$", re.MULTILINE)


def redact(text: str) -> str:
    """Mask what should not be on screen: device addresses and key-sized hex runs.

    An address keeps its vendor half (`aa:bb:cc:xx:xx:xx`), which is not personal. A
    run of 32 or more hex digits (16 bytes, the smallest key) is replaced by its size.
    Spaced payload bytes like `7e 07 05` and uuids are left alone.
    """
    text = _MAC.sub(lambda m: m.group(1) + "xx:xx:xx", text)
    return _LONG_HEX.sub(lambda m: f"[{len(m.group()) // 2} bytes hidden]", text)


# --- the three things the page shows ---------------------------------------------


def library_view(root: Path | None = None) -> dict[str, Any]:
    """Every library entry as plain data, keys left out. A broken entry is reported."""
    base = library.devices_root() if root is None else root
    devices: list[dict[str, Any]] = []
    problems: list[str] = []
    if not base.is_dir():
        return {"devices": devices, "problems": problems}
    for slug in sorted(p.name for p in base.iterdir() if (p / "device.toml").is_file()):
        try:
            meta = library.load_device(slug, root=base)
        except (HaraldError, OSError, ValueError) as exc:
            problems.append(redact(f"{slug}: {exc}"))
            continue
        devices.append(
            {
                "slug": meta.slug,
                "name": meta.name,
                "vendor": meta.vendor,
                "status": meta.status,
                "transport": meta.transport,
                "cipher": meta.cipher or "none",
                "key_scope": meta.key_scope,
                "has_key": meta.key_hex is not None,  # the key itself stays on disk
                "service_uuids": meta.service_uuids,
                "name_hint": meta.name_hint,
                "summary": redact(meta.summary),
                "has_driver": library.driver_path(slug, root=base).is_file(),
                "protocol": _read_text(library.protocol_path(slug, root=base)),
            }
        )
    return {"devices": devices, "problems": problems}


def notes_view(root: Path | None = None) -> list[dict[str, Any]]:
    """The notes of every workspace under `harald-work/`, newest workspace first."""
    base = workspace.DEFAULT_ROOT if root is None else root
    if not base.is_dir():
        return []
    spaces: list[dict[str, Any]] = []
    for folder in sorted(base.iterdir()):
        notes = folder / "notes.md"
        # only what `harald note` writes: a plain slug folder holding a real notes.md
        if not library._SLUG.fullmatch(folder.name) or folder.is_symlink():
            continue
        if notes.is_symlink() or not notes.is_file():
            continue
        entries = _split_notes(_read_text(notes))
        if not entries:
            continue
        stamps = [e["ts"] for e in entries if e["ts"]]
        spaces.append(
            {
                "slug": folder.name,
                "count": len(entries),
                "first": min(stamps, default=""),
                "last": max(stamps, default=""),
                "has_driver": (folder / "driver.py").is_file(),
                "entries": entries[-MAX_NOTE_ENTRIES:],
            }
        )
    spaces.sort(key=lambda s: s["last"], reverse=True)
    return spaces


def timeline_view(capture: Path | None) -> dict[str, Any]:
    """The capture's events as plain data, or the demo session when there is none."""
    if capture is None:
        events = demo_events()
        return {
            "source": "demo",
            "name": "demo data",
            "events": events,
            "total": len(events),
            "warnings": [],
            "start": None,
        }
    timeline = build_timeline(capture)
    start = timeline.events[0].ts if timeline.events else 0.0
    events = []
    for e in timeline.events[:MAX_EVENTS]:
        rfcomm = isinstance(e, RfcommEvent)
        events.append(
            {
                "i": e.index,
                "t": round(e.ts - start, 6),
                "dir": "out" if e.direction == "phone->device" else "in",
                "op": e.op,
                "kind": "rfcomm" if rfcomm else "att",
                "conn": e.conn,
                "handle": None if rfcomm else e.handle,
                "uuid": None if rfcomm else e.uuid,
                "channel": e.channel if rfcomm else None,
                "len": len(e.value),
                "hex": e.value[:MAX_VALUE_BYTES].hex(),
            }
        )
    return {
        "source": "capture",
        "name": capture.name,  # the file name only, never where it lives
        "events": events,
        "total": len(timeline.events),
        "warnings": list(timeline.warnings),
        "start": _iso(start) if timeline.events else None,
    }


def build_payload(
    capture: Path | None,
    *,
    devices_root: Path | None = None,
    notes_root: Path | None = None,
) -> dict[str, Any]:
    """Everything the page shows, as one json-ready dict."""
    spaces = notes_view(notes_root)
    sample_notes = capture is None and not spaces
    return {
        "version": __version__,
        "timeline": timeline_view(capture),
        "library": library_view(devices_root),
        "notes": demo_notes() if sample_notes else spaces,
        "notes_are_sample": sample_notes,
    }


# --- demo data -------------------------------------------------------------------

_DEMO_FFE1, _DEMO_FFE2, _DEMO_BATTERY = (
    sig_uuid(0xFFE1),
    sig_uuid(0xFFE2),
    sig_uuid(0x2A19),
)


def demo_events() -> list[dict[str, Any]]:
    """A made-up session with a lamp (le) and a headset (classic). Always the same."""
    rng = random.Random(0x4A)
    rows: list[tuple[float, dict[str, Any]]] = []

    def att(t, direction, op, handle, uuid, value):
        rows.append(
            (
                t,
                {
                    "dir": direction,
                    "op": op,
                    "kind": "att",
                    "conn": 0x0040,
                    "handle": handle,
                    "uuid": uuid,
                    "channel": None,
                    "value": value,
                },
            )
        )

    def rfcomm(t, direction, op, value=b""):
        rows.append(
            (
                t,
                {
                    "dir": direction,
                    "op": op,
                    "kind": "rfcomm",
                    "conn": 0x000B,
                    "handle": None,
                    "uuid": None,
                    "channel": 9,
                    "value": value,
                },
            )
        )

    def frame(command: int, *args: int) -> bytes:
        body = bytes([0x7E, len(args) + 2, command, *args])
        return body + bytes([sum(body) & 0xFF, 0xEF])

    # the lamp: power on, a brightness sweep, colours, a scene, power off
    t = 0.4
    att(t, "out", "read_req", 0x0016, _DEMO_BATTERY, b"")
    att(t + 0.06, "in", "read_rsp", 0x0016, _DEMO_BATTERY, bytes([87]))
    t = 2.1
    att(t, "out", "write_cmd", 0x0012, _DEMO_FFE1, frame(0x04, 0x01))
    att(t + 0.09, "in", "notify", 0x0014, _DEMO_FFE2, frame(0x84, 0x01, 0x64))
    t = 6.0
    for level in range(10, 101, 6):  # dragging the brightness slider
        att(t, "out", "write_cmd", 0x0012, _DEMO_FFE1, frame(0x01, level))
        t += rng.uniform(0.07, 0.16)
    att(t + 0.1, "in", "notify", 0x0014, _DEMO_FFE2, frame(0x81, 100))
    t = 14.5
    for _ in range(9):  # tapping colours
        rgb = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        att(t, "out", "write_cmd", 0x0012, _DEMO_FFE1, frame(0x05, 0x03, *rgb))
        att(
            t + rng.uniform(0.05, 0.12),
            "in",
            "notify",
            0x0014,
            _DEMO_FFE2,
            frame(0x85, *rgb),
        )
        t += rng.uniform(0.9, 2.2)
    t = 34.0
    att(t, "out", "write_req", 0x0012, _DEMO_FFE1, frame(0x0B, 0x02, 0x40))
    for beat in range(24):  # the scene reports each step
        level = 20 + (beat * 37) % 80
        att(
            t + 0.5 + beat * 0.5, "in", "notify", 0x0014, _DEMO_FFE2, frame(0x8B, level)
        )
    t = 48.0
    att(t, "out", "read_req", 0x0016, _DEMO_BATTERY, b"")
    att(t + 0.05, "in", "read_rsp", 0x0016, _DEMO_BATTERY, bytes([86]))
    att(50.2, "out", "write_cmd", 0x0012, _DEMO_FFE1, frame(0x04, 0x00))
    att(50.3, "in", "notify", 0x0014, _DEMO_FFE2, frame(0x84, 0x00, 0x00))

    # the headset: open the channel, a handshake, mode changes, status reports
    def packet(kind: int, seq: int, body: bytes) -> bytes:
        inner = bytes([kind, seq]) + len(body).to_bytes(4, "big") + body
        return b"\x3e" + inner + bytes([sum(inner) & 0xFF]) + b"\x3c"

    t = 56.0
    rfcomm(t, "out", "rfcomm_open")
    rfcomm(t + 0.3, "out", "rfcomm", packet(0x0C, 0, bytes([0x00, 0x00])))
    rfcomm(t + 0.42, "in", "rfcomm", packet(0x01, 0, b""))
    rfcomm(t + 0.5, "in", "rfcomm", packet(0x0C, 0, bytes([0x01, 0x00, 0x40, 0x10])))
    t = 60.0
    for seq, mode in enumerate((0x11, 0x00, 0x01, 0x11, 0x00), 1):
        rfcomm(
            t, "out", "rfcomm", packet(0x0C, seq & 1, bytes([0x68, 0x15, 0x01, mode]))
        )
        rfcomm(t + 0.08, "in", "rfcomm", packet(0x01, seq & 1, b""))
        rfcomm(
            t + 0.21,
            "in",
            "rfcomm",
            packet(0x0C, seq & 1, bytes([0x69, 0x15, 0x01, mode, 0x14])),
        )
        t += rng.uniform(3.0, 5.5)
    for n in range(6):  # battery reports
        level = 78 - n
        rfcomm(
            82.0 + n * 2.0,
            "in",
            "rfcomm",
            packet(0x0C, n & 1, bytes([0x23, 0x00, level])),
        )
    rfcomm(95.0, "out", "rfcomm_close")

    rows.sort(key=lambda row: row[0])
    events = []
    for index, (seconds, row) in enumerate(rows, 1):
        value = row.pop("value")
        events.append(
            {
                "i": index,
                "t": round(seconds - rows[0][0], 6),
                **row,
                "len": len(value),
                "hex": value.hex(),
            }
        )
    return events


def demo_notes() -> list[dict[str, Any]]:
    """Sample notes for the demo, so the notes section is not blank on first run."""
    stamps = (
        "2026-01-12T18:04:10+00:00",
        "2026-01-12T18:21:47+00:00",
        "2026-01-12T18:40:02+00:00",
        "2026-01-13T09:15:33+00:00",
    )
    texts = (
        "scan: demo-lamp advertises ffe0. writes go to ffe1, notifications come back on ffe2.",
        "frames are 7e <len> <cmd> <args> <sum> ef. the sum is the low byte of what precedes it.",
        "cmd 04 is power (01 on, 00 off). cmd 01 is brightness, 0 to 100. cmd 05 03 is rgb.",
        "driver works: uv run harald-work/demo-lamp/driver.py power on",
    )
    entries = list(zip(stamps, texts, strict=True))
    return [
        {
            "slug": "demo-lamp",
            "count": len(entries),
            "first": entries[0][0],
            "last": entries[-1][0],
            "has_driver": True,
            "entries": [{"ts": ts, "text": text} for ts, text in entries],
        }
    ]


# --- the server ------------------------------------------------------------------


class DashboardServer(ThreadingHTTPServer):
    """Serves the page under `/<token>/` on the loopback interface, and nothing else."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, port: int, payload: Callable[[], dict[str, Any]]) -> None:
        super().__init__((HOST, port), _Handler)
        self.token = secrets.token_urlsafe(24)
        self.payload = payload
        self.assets = {
            path: ((files("harald") / "web" / name).read_bytes(), content_type)
            for path, (name, content_type) in _ASSETS.items()
        }

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/{self.token}/"

    def allowed_hosts(self) -> frozenset[str]:
        return frozenset({f"{HOST}:{self.port}", f"localhost:{self.port}"})


class _Handler(BaseHTTPRequestHandler):
    server: DashboardServer
    server_version = "harald"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def version_string(self) -> str:
        return "harald"  # no python or library version for a stranger to read

    def do_GET(self) -> None:
        self._serve(body=True)

    def do_HEAD(self) -> None:
        self._serve(body=False)

    def _refuse_method(self) -> None:
        self._send(405, b"read-only\n", "text/plain; charset=utf-8", allow="GET, HEAD")

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _refuse_method
    do_CONNECT = do_TRACE = _refuse_method

    def _serve(self, *, body: bool) -> None:
        # the host check comes first: a rebinding page reaches this server under its
        # own name, and gets nothing, not even whether the token was right
        if self.headers.get("Host", "").lower() not in self.server.allowed_hosts():
            return self._send(
                403, b"forbidden\n", "text/plain; charset=utf-8", body=body
            )
        token, slash, rest = self.path.split("?", 1)[0].lstrip("/").partition("/")
        if not hmac.compare_digest(token.encode(), self.server.token.encode()):
            return self._send(
                404, b"not found\n", "text/plain; charset=utf-8", body=body
            )
        if not slash:  # /<token> -> /<token>/ so the page's relative urls resolve
            return self._send(308, b"", "text/plain", body=body, location=f"/{token}/")
        if rest == _DATA_PATH:
            try:
                data = json.dumps(self.server.payload(), separators=(",", ":"))
            except (HaraldError, OSError, ValueError) as exc:
                message = json.dumps({"error": redact(str(exc) or type(exc).__name__)})
                return self._send(500, message.encode(), "application/json", body=body)
            return self._send(200, data.encode(), "application/json", body=body)
        asset = self.server.assets.get(rest)
        if asset is None:
            return self._send(
                404, b"not found\n", "text/plain; charset=utf-8", body=body
            )
        self._send(200, asset[0], asset[1], body=body)

    def _send(
        self,
        status: int,
        content: bytes,
        content_type: str,
        *,
        body: bool = True,
        allow: str = "",
        location: str = "",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        for name, value in _HEADERS.items():
            self.send_header(name, value)
        if allow:
            self.send_header("Allow", allow)
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if body:
            self.wfile.write(content)

    def log_message(self, format: str, *args: Any) -> None:
        """Stay quiet: request lines would print the private url to the terminal."""


def make_server(
    capture: Path | None,
    *,
    port: int = 0,
    devices_root: Path | None = None,
    notes_root: Path | None = None,
) -> DashboardServer:
    """Check the capture reads, then bind the server. The caller serves and closes it."""
    if capture is not None:
        capture = Path(capture)
        build_timeline(
            capture
        )  # a missing or malformed capture fails here, before binding

    def payload() -> dict[str, Any]:
        # built per request, so a reload picks up new notes and a rewritten capture
        return build_payload(capture, devices_root=devices_root, notes_root=notes_root)

    return DashboardServer(port, payload)


def run(capture: Path | None, *, port: int = 0, open_browser: bool = True) -> int:
    """Serve the dashboard until ctrl-c. `port` 0 lets the system pick a free one."""
    server = make_server(capture, port=port)
    showing = f"capture {Path(capture).name}" if capture is not None else "demo data"
    print(f"harald dashboard ({showing}): {server.url}")
    print(
        "read-only, this machine only. the address is private to this run. ctrl-c stops it."
    )
    sys.stdout.flush()
    if open_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


# --- helpers ---------------------------------------------------------------------


def _read_text(path: Path) -> str:
    """A text file's start, redacted; empty when it is missing or unreadable."""
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_TEXT_BYTES)
    except OSError:
        return ""
    return redact(raw.decode("utf-8", errors="replace"))


def _split_notes(text: str) -> list[dict[str, str]]:
    """Split `notes.md` at the `## <iso time>` headings `harald note` writes."""
    marks = list(_NOTE_HEADING.finditer(text))
    entries: list[dict[str, str]] = []
    head = text[: marks[0].start()] if marks else text
    if head.strip():  # hand-written text before the first dated note
        entries.append({"ts": "", "text": head.strip()})
    for mark, following in zip(marks, [*marks[1:], None], strict=True):
        end = following.start() if following else len(text)
        entries.append({"ts": mark.group(1), "text": text[mark.end() : end].strip()})
    return entries


def _iso(epoch: float) -> str | None:
    try:
        return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None
