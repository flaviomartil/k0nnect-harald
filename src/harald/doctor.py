"""Local installation checks. A radio probe is always explicit."""

import asyncio
import json
import platform
import shutil
import sys
from importlib.metadata import version
from pathlib import Path

from harald import __version__, ble, library
from harald.errors import HaraldError


def report(probe=False):
    checks = []

    def check(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    check("harald", "ok", __version__)
    check("python", "ok", platform.python_version())
    supported = sys.platform in {"darwin", "linux", "win32"}
    check(
        "system",
        "ok" if supported else "warn",
        platform.system().lower() + " " + platform.release(),
    )
    check("bleak", "ok", version("bleak"))
    if sys.platform == "linux":
        bus = Path("/run/dbus/system_bus_socket").exists()
        check(
            "system bus",
            "ok" if bus else "warn",
            "socket present" if bus else "check d-bus and bluetoothd",
        )
    if sys.platform == "win32":
        check("classic", "skip", "windows supports experimental ble only")
    try:
        count = len(library.list_devices())
        check("library", "ok" if count else "warn", f"{count} device(s)")
    except (OSError, ValueError, HaraldError) as exc:
        check("library", "error", str(exc))
    for tool, purpose in [
        ("uv", "library drivers"),
        ("jadx", "android app analysis"),
        ("idevicebtlogger", "iphone captures"),
    ]:
        check(tool, "ok" if shutil.which(tool) else "optional", purpose)
    if probe:
        try:
            found = asyncio.run(ble.scan(3))
            check("ble scan", "ok", f"{len(found)} advertisements in 3s")
        except (ble.BleakError, HaraldError, OSError, RuntimeError, ValueError) as exc:
            check("ble scan", "error", f"{exc} {getattr(exc, 'hint', '')}".strip())
    else:
        check("ble scan", "skip", "run harald doctor --scan to check radio access")
    return checks


def run(args):
    checks = report(args.scan)
    if args.json:
        print(json.dumps(checks))
    else:
        for row in checks:
            print("{status:<9} {name:<16} {detail}".format(**row))
    return int(any(row["status"] == "error" for row in checks))
