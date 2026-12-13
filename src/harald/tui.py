"""A keyboard-first, read-only BLE explorer."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Footer, Log, OptionList, Static

from harald import arm, ble, explorer
from harald.errors import HaraldError


def clean(value):
    return "".join(c if c.isprintable() else " " for c in value)


def label(device):
    strength = max(1, min(5, (100 + device.rssi) // 10))
    return Text.assemble(
        (clean(device.name or "Unnamed")[:18].ljust(19), "bold"),
        ("▮" * strength + "·" * (5 - strength), "#d69f72"),
        f" {device.rssi:>4}",
    )


class Explorer(App):
    TITLE = "harald"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    Screen { background: #1b1b1a; color: #f4ecd9; }
    #brand { background: #c8102e; color: #ffffff; text-style: bold; padding: 0 1; height: 1; }
    #guide { height: auto; color: #dec7a4; padding: 1 2 0 2; }
    Horizontal { padding: 0 1; }
    Horizontal.narrow { layout: vertical; }
    OptionList, VerticalScroll, Log {
        border: round #57534b; border-title-color: #dec7a4;
        background: #1b1b1a; color: #f4ecd9; padding: 0 1;
        scrollbar-size: 1 1;
    }
    OptionList { width: 37; height: 1fr; }
    .narrow OptionList { width: 1fr; height: 5; }
    .narrow VerticalScroll { height: 1fr; }
    OptionList:focus, VerticalScroll:focus { border: round #da3044; }
    OptionList:focus > .option-list--option-highlighted { background: #a70d27; color: white; }
    #name { color: #f4ecd9; text-style: bold; }
    #grant { color: #e2b479; }
    #events { height: 6; margin: 0 1; }
    Footer { background: #2b2b2b; }
    """
    BINDINGS = [  # noqa: RUF012 - Textual declares a class-level list
        ("r", "refresh_devices", "Refresh"),
        ("a", "auto", "Auto"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, demo=False):
        super().__init__()
        self.demo = demo
        self.devices = []
        self.snapshots = {}
        self.busy = False
        self.auto = False
        self.round = 0
        self._narrow = False

    def brand_text(self, narrow=False):
        if narrow:
            mode = "OFFLINE DEMO" if self.demo else "LIVE BLE"
            return f"  HARALD  /  {mode}  /  READ ONLY"
        mode = "OFFLINE DEMO   /   SIMULATED" if self.demo else "LIVE BLE"
        return f"  H A R A L D     /     {mode}     /     READ ONLY"

    def compose(self) -> ComposeResult:
        yield Static(self.brand_text(), id="brand")
        yield Static(
            "↑ ↓  Choose a device    Enter  Inspect services    Tab  Scroll details",
            id="guide",
        )
        with Horizontal():
            yield OptionList(id="nearby")
            with VerticalScroll(id="panel"):
                yield Static(id="name", markup=False)
                yield Static(id="grant", markup=False)
                yield Static(id="details", markup=False)
        events = Log(id="events", max_lines=100, highlight=False)
        # Read-only activity feed: keep it out of the Tab cycle so Tab goes
        # straight between the device list and the inspector.
        events.can_focus = False
        yield events
        yield Footer()

    def on_mount(self):
        self.nearby = self.query_one(OptionList)
        self.nearby.border_title = " Nearby · dBm "
        self.query_one("#panel").border_title = " Inspector "
        self.query_one(Log).border_title = " Activity "
        self.nearby.focus()
        self.set_interval(8, self.tick_scan)
        if not self.demo:
            self.set_interval(3, self.show_grant)
        self.action_refresh_devices()

    def on_resize(self, event):
        # Side by side, the inspector gets what is left of the fixed-width
        # device list, which is too narrow for a full UUID line at 80 cols.
        # Stack below 90 cols so the inspector gets the full width, and hide
        # the activity log there to give the inspector the rows instead.
        narrow = event.size.width < 90
        self.query_one(Horizontal).set_class(narrow, "narrow")
        self.query_one(Log).display = event.size.height >= 22 and not narrow
        if narrow != self._narrow:
            self._narrow = narrow
            self.query_one("#brand", Static).update(self.brand_text(narrow))

    def log_event(self, message):
        self.query_one(Log).write_line(f"{datetime.now():%H:%M:%S}  {clean(message)}")

    def tick_scan(self):
        if self.auto:
            self.action_refresh_devices()

    def action_auto(self):
        self.auto = not self.auto
        self.nearby.border_title = (
            " Nearby · auto 8s " if self.auto else " Nearby · dBm "
        )
        self.log_event("Auto refresh enabled" if self.auto else "Auto refresh paused")

    def action_refresh_devices(self):
        if not self.busy:
            self.busy = True
            self.scan_devices()

    @property
    def selected(self):
        i = self.nearby.highlighted
        if i is not None and i < len(self.devices):
            return self.devices[i]

    def failure(self, exc):
        message = clean(f"{str(exc) or type(exc).__name__} {getattr(exc, 'hint', '')}")
        self.log_event(message)
        self.query_one("#guide", Static).update(Text("Press R to retry · " + message))

    @work
    async def scan_devices(self):
        try:
            self.log_event(
                "Loading simulated advertisements"
                if self.demo
                else "Scanning for 4 seconds…"
            )
            if self.demo:
                devices = [
                    replace(d, rssi=d.rssi + (0, -4, 3)[self.round % 3])
                    for d, _ in explorer.SAMPLES
                ]
                self.round += 1
            else:
                devices = await ble.scan(4)
            previous = self.selected
            self.devices = devices
            self.nearby.clear_options()
            self.nearby.add_options([label(d) for d in devices])
            if devices:
                self.nearby.highlighted = next(
                    (
                        i
                        for i, d in enumerate(devices)
                        if previous and d.address == previous.address
                    ),
                    0,
                )
            self.snapshots = {
                d.address: self.snapshots[d.address]
                for d in devices
                if d.address in self.snapshots
            }
            self.show_device()
            self.log_event(f"{len(devices)} nearby · select a device and press Enter")
            self.query_one("#guide", Static).update(
                "↑ ↓  Choose a device    Enter  Inspect services    Tab  Scroll details"
            )
        except (ble.BleakError, HaraldError, OSError, RuntimeError, ValueError) as exc:
            self.failure(exc)
        finally:
            self.busy = False

    def on_option_list_option_highlighted(self):
        self.show_device()

    def show_grant(self):
        device = self.selected
        text = "Simulated · writes disabled" if self.demo else "No write grant"
        if device and not self.demo:
            try:
                grant = arm.display_grant(device.address)
                if grant:
                    expiry = datetime.fromtimestamp(grant.expires_at).strftime(
                        "%H:%M:%S"
                    )
                    text = f"CLI grant · {grant.writes_left} writes until {expiry}"
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                text = "Grant state unavailable"
        self.query_one("#grant", Static).update(text if device else "")

    def show_device(self):
        device = self.selected
        self.show_grant()
        self.query_one("#panel", VerticalScroll).scroll_home(animate=False)
        title = self.query_one("#name", Static)
        details = self.query_one("#details", Static)
        if not device:
            title.update("No devices found")
            details.update("Press R to scan again.")
            return
        title.update(clean(f"{device.name or 'Unnamed'}  ·  {device.address}"))
        snapshot = self.snapshots.get(device.address)
        if snapshot:
            body = Text("\nDisconnected · last inspection\n", style="#dec7a4")
            for line in snapshot.lines():
                if line.startswith("Battery   "):
                    filled = round(snapshot.battery / 5)
                    body.append(
                        "━" * filled + "┄" * (20 - filled) + "  " + line + "\n",
                        style="bold #9ed6b0",
                    )
                else:
                    style = (
                        "#afa999"
                        if "-" in line or line.startswith("    ")
                        else "bold #f4ecd9"
                    )
                    body.append(line + "\n", style=style)
            details.update(body)
        else:
            details.update(
                "\nAdvertised services\n"
                + ("\n".join(device.service_uuids) or "None listed")
                + "\n\nPress Enter to inspect services and read the standard battery level if available."
            )

    def on_option_list_option_selected(self):
        if self.selected and not self.busy:
            self.busy = True
            self.inspect_device(self.selected)

    @work
    async def inspect_device(self, device):
        try:
            self.log_event(f"Connecting to {device.name or device.address}…")
            self.query_one("#guide", Static).update(
                "Inspecting services…  The connection closes automatically."
            )
            if self.demo:
                await asyncio.sleep(0.15)
                snapshot = next(
                    s for d, s in explorer.SAMPLES if d.address == device.address
                )
            else:
                snapshot = await explorer.inspect(device.address)
            self.snapshots[device.address] = snapshot
            self.log_event(
                f"{device.name or device.address} · {len(snapshot.services)} services · disconnected"
            )
            self.show_device()
            self.query_one("#guide", Static).update(
                "Tab  Focus details    ↑ ↓  Scroll    R  Refresh nearby devices"
            )
        except (ble.BleakError, HaraldError, OSError, RuntimeError, ValueError) as exc:
            self.failure(exc)
        finally:
            self.busy = False
