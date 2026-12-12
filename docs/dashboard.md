# dashboard

a local page for looking at what harald already has on disk: the device library, the
notes your agent kept, and the events in one capture. it only reads. it never opens a
bluetooth connection, and nothing on it leaves your machine.

```sh
harald dashboard                      # demo data, opens your browser
harald dashboard capture.pklg         # a packetlogger or btsnoop capture
harald dashboard capture.pklg --no-open --port 8137
```

it prints an address like `http://127.0.0.1:53124/kq3…/`, opens it unless you pass
`--no-open`, and serves until you press ctrl-c. `--port 0`, the default, lets the
system pick a free port.

## what is on the page

**一 timeline.** every att and rfcomm event in the capture, the same ones
`harald capture open` prints. each characteristic or rfcomm channel gets a lane.
a mark drawn upward in red went from the phone to the device, a mark drawn downward
came back, and a taller mark is a longer payload.

- find by op, uuid, handle or bytes: `notify ffe2`, `h=0x0012`, `7e 07`.
- filter by direction, connection and op.
- zoom with the buttons, ctrl or ⌘ + scroll, a pinch, or a double-click. drag to
  pan. the strip under the chart shows the whole capture; drag it to jump.
- click a mark or a row for its fields and a hex dump. the arrow buttons, or the
  arrow keys while the chart has focus, step through the filtered events.
  `+`, `-` and `0` zoom from the keyboard.

with no capture, the timeline shows a made-up session with a lamp and a headset and
says "demo data" at the top. a capture with more than 20,000 events shows the first
20,000 and says so; payloads longer than 1024 bytes show their first 1024.

**二 devices.** the library, searchable by name, vendor, uuid or any word in an
entry's `protocol.md`. open an entry to read its protocol and the command that
drives it.

**三 notes.** what `harald note <slug> <text>` wrote under `harald-work/` in the
folder you started the dashboard from, grouped by workspace and newest first, with a
search across all of it. reload the page to pick up new notes.

## how it stays private

- the server listens on `127.0.0.1` only. other machines on your network cannot
  reach it.
- every address sits under a random token made fresh each run. without it the
  server answers "not found" to everything, so another user or program on the same
  machine cannot guess its way in. treat the address like a password while the
  dashboard runs; it stops working when you press ctrl-c.
- the `Host` header has to name `127.0.0.1` or `localhost` on the dashboard's port.
  a web page that points its own domain at your machine (dns rebinding) is refused.
- only `GET` and `HEAD` exist. there are four fixed paths: the page, its stylesheet,
  its script and one json document. nothing from a request is ever
  turned into a file path, so there is no way to browse the disk.
- the page loads no fonts, scripts, images or analytics from the network, and a
  content security policy stops it from doing so. responses are never cached, and
  the address is not sent in a referer.
- the server's log is off, so the private address is not repeated in your terminal.

## what it leaves out

- a library key is never sent to the page. an entry only says whether it has one.
- device addresses in notes and protocols keep their vendor half and lose the rest
  (`aa:bb:cc:xx:xx:xx`).
- a run of 32 or more hex digits, the size of the smallest key, is replaced by
  `[16 bytes hidden]`. spaced payload bytes like `7e 07 05` and uuids are kept.
- the capture is named by its file name, never its folder.
- notes are read only from plain `harald-work/<slug>/notes.md` files. links that
  point elsewhere are skipped.

the payload bytes in the timeline are shown as captured: reading them is the point.
they stay between the server and your browser on this machine, but they are whatever
the vendor app sent, so think before you share a screenshot.

## from python

```python
from pathlib import Path
from harald import dashboard

dashboard.run(Path("capture.pklg"), port=0, open_browser=True)  # blocks; returns 0
```

`dashboard.make_server(capture)` returns the bound server without starting it, with
its `url`, `port` and `token`, for tests and tools that want to serve it themselves.
it is standard library only.
