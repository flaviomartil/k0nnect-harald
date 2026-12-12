"""The local dashboard: what it shows, what it hides and who may ask for it."""

import http.client
import json
import re
import threading
from importlib.resources import files
from pathlib import Path

import pytest
from capture_helpers import mixed_capture, write_capture

from harald import dashboard, workspace
from harald.errors import CaptureFormatError

WEB = files("harald") / "web"
KEY = "00112233445566778899aabbccddeeff"


def _device(root: Path, slug: str, extra: str = "", protocol: str = "") -> None:
    folder = root / slug
    folder.mkdir(parents=True)
    (folder / "device.toml").write_text(
        f'name = "{slug} lamp"\nvendor = "acme"\nstatus = "decoded"\n{extra}',
        encoding="utf-8",
    )
    if protocol:
        (folder / "protocol.md").write_text(protocol, encoding="utf-8")


@pytest.fixture
def roots(tmp_path):
    """An empty library and an empty harald-work, away from the real ones."""
    devices, notes = tmp_path / "devices", tmp_path / "harald-work"
    devices.mkdir()
    notes.mkdir()
    return devices, notes


@pytest.fixture
def served(tmp_path, roots):
    """A running dashboard over a small capture; yields (server, get)."""
    capture = write_capture(tmp_path, discovery=True, writes=[bytes.fromhex("7e0705")])
    server = dashboard.make_server(capture, devices_root=roots[0], notes_root=roots[1])
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()

    def get(path, *, method="GET", host=None, connect="127.0.0.1"):
        conn = http.client.HTTPConnection(connect, server.port, timeout=5)
        conn.putrequest(method, path, skip_host=True)
        conn.putheader("Host", host or f"127.0.0.1:{server.port}")
        conn.endheaders()
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response, body

    yield server, get
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


# --- the data ----------------------------------------------------------------------


def test_demo_data_stands_in_when_there_is_no_capture(roots):
    payload = dashboard.build_payload(None, devices_root=roots[0], notes_root=roots[1])
    timeline = payload["timeline"]
    assert timeline["source"] == "demo" and timeline["name"] == "demo data"
    assert timeline["total"] == len(timeline["events"]) > 50
    assert {e["kind"] for e in timeline["events"]} == {"att", "rfcomm"}
    assert {e["dir"] for e in timeline["events"]} == {"out", "in"}
    times = [e["t"] for e in timeline["events"]]
    assert times == sorted(times) and times[0] == 0
    assert [e["i"] for e in timeline["events"]] == list(range(1, len(times) + 1))
    assert all(len(e["hex"]) == 2 * e["len"] for e in timeline["events"])
    assert dashboard.demo_events() == dashboard.demo_events()  # the same every run
    # with no notes of the user's own, the demo brings sample ones and says so
    assert payload["notes_are_sample"] is True
    assert payload["notes"][0]["slug"] == "demo-lamp"
    json.dumps(payload)  # all of it is plain data


def test_a_capture_becomes_plain_events(tmp_path, roots):
    capture = write_capture(tmp_path, discovery=True, writes=[bytes.fromhex("7e0705")])
    payload = dashboard.build_payload(
        capture, devices_root=roots[0], notes_root=roots[1]
    )
    timeline = payload["timeline"]
    assert timeline["source"] == "capture" and timeline["total"] == 1
    assert timeline["events"] == [
        {
            "i": 1,
            "t": 0.0,
            "dir": "out",
            "op": "write_cmd",
            "kind": "att",
            "conn": 0x0040,
            "handle": 0x0012,
            "uuid": "0000ffe1-0000-1000-8000-00805f9b34fb",
            "channel": None,
            "len": 3,
            "hex": "7e0705",
        }
    ]
    # a real capture never gets sample notes mixed in
    assert payload["notes"] == [] and payload["notes_are_sample"] is False


def test_the_capture_is_named_without_its_path(tmp_path, roots):
    capture = write_capture(tmp_path, discovery=False, writes=[b"\x01"])
    payload = dashboard.build_payload(
        capture, devices_root=roots[0], notes_root=roots[1]
    )
    assert payload["timeline"]["name"] == "capture.pklg"
    assert str(tmp_path) not in json.dumps(payload)
    assert "toggle bluetooth off and on" in payload["timeline"]["warnings"][0]


def test_classic_events_carry_their_channel(tmp_path):
    events = dashboard.timeline_view(mixed_capture(tmp_path))["events"]
    rfcomm = [e for e in events if e["kind"] == "rfcomm"]
    assert rfcomm and all(
        e["channel"] is not None and e["handle"] is None for e in rfcomm
    )


def test_long_captures_and_payloads_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "MAX_EVENTS", 2)
    monkeypatch.setattr(dashboard, "MAX_VALUE_BYTES", 4)
    capture = write_capture(tmp_path, discovery=True, writes=[bytes(range(10))] * 5)
    timeline = dashboard.timeline_view(capture)
    assert timeline["total"] == 5 and len(timeline["events"]) == 2
    assert timeline["events"][0]["len"] == 10
    assert timeline["events"][0]["hex"] == "00010203"


def test_library_keys_never_reach_the_page(roots):
    devices, _ = roots
    _device(
        devices,
        "demo",
        f'key_scope = "app-wide"\nkey_hex = "{KEY}"\ncipher = "aes-ecb"\n'
        'summary = "a lamp"\nservice_uuids = ["ffe0"]\n',
        protocol=f"# demo\nthe key is {KEY}. the lamp is aa:bb:cc:dd:ee:ff.\n",
    )
    _device(devices, "broken", 'key_scope = "per-unit"\nkey_hex = "aabb"\n')
    view = dashboard.library_view(devices)
    [entry] = view["devices"]
    assert entry["slug"] == "demo" and entry["has_key"] is True
    assert entry["cipher"] == "aes-ecb" and entry["service_uuids"] == ["ffe0"]
    assert "key_hex" not in entry
    assert KEY not in json.dumps(view)
    assert "[16 bytes hidden]" in entry["protocol"]
    assert "aa:bb:cc:xx:xx:xx" in entry["protocol"]
    # an entry that breaks the keys rule is reported, not shown
    assert len(view["problems"]) == 1 and view["problems"][0].startswith("broken:")


def test_notes_are_split_by_their_dated_headings(roots):
    _, notes = roots
    workspace.append_note("lamp", "found ffe1", root=notes, now=1_800_000_000)
    workspace.append_note(
        "lamp", f"key {KEY}\nat AA-BB-CC-DD-EE-FF", root=notes, now=1_800_000_060
    )
    workspace.append_note(
        "older", "7e 07 05 turns it on", root=notes, now=1_700_000_000
    )
    (notes / "empty").mkdir()
    (notes / "Not A Slug").mkdir()
    (notes / "Not A Slug" / "notes.md").write_text("## 2026-01-01T00:00:00+00:00\nno\n")
    spaces = dashboard.notes_view(notes)
    assert [s["slug"] for s in spaces] == ["lamp", "older"]  # newest work first
    lamp = spaces[0]
    assert lamp["count"] == 2 and lamp["first"] < lamp["last"]
    assert lamp["entries"][0] == {
        "ts": "2027-01-15T08:00:00+00:00",
        "text": "found ffe1",
    }
    assert lamp["entries"][1]["text"] == "key [16 bytes hidden]\nat AA-BB-CC-xx:xx:xx"
    # spaced payload bytes are the point of a note, and stay
    assert spaces[1]["entries"][0]["text"] == "7e 07 05 turns it on"


def test_notes_do_not_follow_links_out_of_the_workspace(tmp_path, roots):
    _, notes = roots
    secret = tmp_path / "secret.md"
    secret.write_text("## 2026-01-01T00:00:00+00:00\nprivate\n")
    (notes / "linked").mkdir()
    (notes / "linked" / "notes.md").symlink_to(secret)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.md").write_text("## 2026-01-01T00:00:00+00:00\nprivate\n")
    (notes / "folder").symlink_to(outside, target_is_directory=True)
    assert dashboard.notes_view(notes) == []


def test_redact_leaves_uuids_and_short_hex_alone():
    text = (
        "956c7b26-d49a-4ba8-b03f-b17d393cb6e2 7e0705 0000ffe100001000800000805f9b34fb"
    )
    kept = "956c7b26-d49a-4ba8-b03f-b17d393cb6e2 7e0705 [16 bytes hidden]"
    assert dashboard.redact(text) == kept


# --- the server --------------------------------------------------------------------


def test_the_page_and_its_data_are_served_under_the_token(served):
    server, get = served
    assert re.fullmatch(rf"http://127\.0\.0\.1:{server.port}/[\w-]{{32}}/", server.url)
    assert server.server_address[0] == "127.0.0.1"
    base = f"/{server.token}/"
    response, body = get(base)
    assert response.status == 200
    assert response.getheader("Content-Type") == "text/html; charset=utf-8"
    assert b"harald" in body
    for name in ("app.css", "app.js"):
        assert get(base + name)[0].status == 200
    response, body = get(base + "api/data")
    assert response.getheader("Content-Type") == "application/json"
    data = json.loads(body)
    assert data["timeline"]["name"] == "capture.pklg"
    assert data["timeline"]["events"][0]["hex"] == "7e0705"
    # localhost is this machine too
    assert get(base, host=f"localhost:{server.port}")[0].status == 200
    # the bare token moves to the folder, so the page's relative urls resolve
    response, _ = get(f"/{server.token}")
    assert response.status == 308 and response.getheader("Location") == base


def test_every_answer_carries_the_lockdown_headers(served):
    server, get = served
    for path in (f"/{server.token}/", f"/{server.token}/api/data", "/nope"):
        response, _ = get(path)
        csp = response.getheader("Content-Security-Policy")
        assert "default-src 'none'" in csp and "connect-src 'self'" in csp
        assert "unsafe" not in csp and "http" not in csp
        assert response.getheader("Cache-Control") == "no-store"
        assert response.getheader("Referrer-Policy") == "no-referrer"
        assert response.getheader("X-Content-Type-Options") == "nosniff"
        assert response.getheader("X-Frame-Options") == "DENY"
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert response.getheader("Server") == "harald"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/index.html",
        "/app.js",
        "/api/data",
        "/wrong-token/",
        "/wrong-token/api/data",
    ],
)
def test_nothing_is_served_without_the_token(served, path):
    _, get = served
    response, body = get(path)
    assert response.status == 404 and body == b"not found\n"


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:80", "127.0.0.1", "", "0.0.0.0"]
)
def test_a_foreign_host_header_is_refused_even_with_the_token(served, host):
    server, get = served
    if host in ("127.0.0.1", "0.0.0.0") and server.port == 80:
        pytest.skip("the default port would make this host right")
    response, body = get(f"/{server.token}/api/data", host=host or " ")
    assert response.status == 403 and b"7e0705" not in body


@pytest.mark.parametrize(
    "rest",
    [
        "../pyproject.toml",
        "..%2f..%2fpyproject.toml",
        "%2e%2e/dashboard.py",
        "app.js/../../dashboard.py",
        "/etc/passwd",
        "index.html",
        "api/",
        "api/data/extra",
        "web/app.js",
        "devices/wh-1000xm5/device.toml",
    ],
)
def test_only_the_fixed_paths_exist(served, rest):
    server, get = served
    response, body = get(f"/{server.token}/{rest}")
    assert response.status == 404 and body == b"not found\n"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_it_is_read_only(served, method):
    server, get = served
    response, _ = get(f"/{server.token}/api/data", method=method)
    assert response.status == 405 and response.getheader("Allow") == "GET, HEAD"


def test_head_sends_headers_only(served):
    server, get = served
    response, body = get(f"/{server.token}/api/data", method="HEAD")
    assert response.status == 200 and body == b""
    assert int(response.getheader("Content-Length")) > 0


def test_a_reload_picks_up_new_notes(served, roots):
    server, get = served
    path = f"/{server.token}/api/data"
    assert json.loads(get(path)[1])["notes"] == []
    workspace.append_note("lamp", "found ffe1", root=roots[1])
    assert json.loads(get(path)[1])["notes"][0]["slug"] == "lamp"


def test_each_run_gets_its_own_token(roots):
    tokens = set()
    for _ in range(3):
        server = dashboard.make_server(None, devices_root=roots[0], notes_root=roots[1])
        tokens.add(server.token)
        server.server_close()
    assert len(tokens) == 3


def test_a_bad_capture_fails_before_anything_is_served(tmp_path):
    with pytest.raises(OSError):
        dashboard.make_server(tmp_path / "missing.pklg")
    junk = tmp_path / "junk.pklg"
    junk.write_bytes(b"not a capture")
    with pytest.raises(CaptureFormatError):
        dashboard.make_server(junk)


def test_run_prints_the_private_url_and_opens_it_only_when_asked(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(dashboard.webbrowser, "open", opened.append)

    def interrupted(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(dashboard.DashboardServer, "serve_forever", interrupted)
    assert dashboard.run(None, port=0, open_browser=False) == 0
    out = capsys.readouterr().out
    [url] = re.findall(r"http://127\.0\.0\.1:\d+/[\w-]+/", out)
    assert "demo data" in out and opened == []
    assert dashboard.run(None, port=0, open_browser=True) == 0
    assert len(opened) == 1 and opened[0].startswith("http://127.0.0.1:")
    assert opened[0] != url  # a new token and port each run


# --- the page ----------------------------------------------------------------------


def test_the_page_loads_nothing_from_anywhere_else():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for text in (html, css, script):
        assert not re.search(r"https?://|//[a-z0-9-]+\.[a-z]", text, re.IGNORECASE)
        assert "@import" not in text and "url(" not in text
    # the content security policy forbids inline code, so there must be none
    assert re.findall(r"<script[^>]*>", html) == ['<script src="app.js">']
    assert "<style" not in html and " style=" not in html
    assert not re.search(r"\son[a-z]+=", html)
    # the script reads one fixed, relative address and never builds html from data
    assert re.findall(r"fetch\(([^,)]*)", script) == ['"api/data"']
    for banned in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
    ):
        assert banned not in script
    for banned in (
        "XMLHttpRequest",
        "WebSocket",
        "sendBeacon",
        "EventSource",
        "localStorage",
    ):
        assert banned not in script


def test_the_page_wears_the_harald_colours():
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for colour in ("#f3efe6", "#161616", "#c8102e"):
        assert colour in css
    assert "gradient" not in css
