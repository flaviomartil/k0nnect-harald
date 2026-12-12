"""Experimental windows support: the arm lock, the hints and bleak's winrt errors.

Most of these run anywhere: `sys.platform` is set to win32 for the hints, and the
arm lock is driven through a fake `msvcrt` with `fcntl` taken away. The tests marked
`windows_only` use the real `msvcrt` and run in .github/workflows/windows.yml.
"""

import os
import subprocess
import sys
import textwrap

import pytest
from bleak.exc import (
    BleakBluetoothNotAvailableError,
    BleakBluetoothNotAvailableReason,
    BleakError,
)

from harald import arm as arm_module
from harald import ble, hints
from harald.arm import arm, consume_write, disarm, live_grant, status
from harald.errors import BluetoothUnavailable, DeviceNotFound, WriteDenied

SVC = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHR = "0000ffe1-0000-1000-8000-00805f9b34fb"
# windows gives a ble device its mac address, not a per-machine uuid as macos does
WIN_ADDR = "AA:BB:CC:11:22:33"
UNREACHABLE = "Could not get GATT services: Unreachable"

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs windows")


@pytest.fixture
def on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


class FakeMsvcrt:
    """`msvcrt.locking` on byte ranges, shared by every handle in this process the
    way windows shares them between processes: a range one handle holds cannot be
    locked through another."""

    LK_UNLCK, LK_LOCK, LK_NBLCK = 0, 1, 2

    def __init__(self, busy_tries: int = 0) -> None:
        self.held: dict[int, int] = {}  # locked offset -> the fd holding it
        self.calls: list[tuple[str, int]] = []
        self.busy_tries = busy_tries  # pretend another process holds it this long

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        assert nbytes == 1
        offset = os.lseek(fd, 0, os.SEEK_CUR)
        self.calls.append(({0: "unlock", 1: "lock", 2: "try"}[mode], offset))
        if mode == self.LK_UNLCK:
            if self.held.get(offset) != fd:
                raise OSError(13, "unlocking a range this handle does not hold")
            del self.held[offset]
            return
        if self.busy_tries or offset in self.held:
            self.busy_tries = max(0, self.busy_tries - 1)
            raise OSError(36, "resource deadlock would occur")
        self.held[offset] = fd


@pytest.fixture
def fake_msvcrt(monkeypatch):
    """The arm gate as on windows: no fcntl, a fake msvcrt and no real waits."""
    fake = FakeMsvcrt()
    monkeypatch.setattr(arm_module, "fcntl", None)
    monkeypatch.setattr(arm_module, "msvcrt", fake)
    monkeypatch.setattr(arm_module, "_LOCK_PAUSE", 0)
    return fake


# -- the arm lock -------------------------------------------------------------------


def test_arm_gate_works_on_msvcrt_locking(home, fake_msvcrt):
    arm(WIN_ADDR, writes=2, minutes=10, now=0)
    assert consume_write(WIN_ADDR.lower(), SVC, CHR, now=1).writes_left == 1
    assert consume_write(WIN_ADDR.replace(":", "-"), SVC, CHR, now=2).writes_left == 0
    with pytest.raises(WriteDenied):
        consume_write(WIN_ADDR, SVC, CHR, now=3)
    assert fake_msvcrt.held == {}  # every lock was let go


def test_msvcrt_locks_and_unlocks_byte_zero(home, fake_msvcrt):
    arm(WIN_ADDR, now=0)
    assert fake_msvcrt.calls == [("try", 0), ("unlock", 0)]


def test_msvcrt_waits_for_a_lock_another_process_holds(home, fake_msvcrt):
    fake_msvcrt.busy_tries = 3
    arm(WIN_ADDR, writes=5, now=0)
    assert [c for c, _ in fake_msvcrt.calls] == ["try"] * 4 + ["unlock"]
    assert live_grant(WIN_ADDR, now=1).writes_left == 5


def test_msvcrt_lock_is_let_go_when_the_body_fails(home, fake_msvcrt):
    with pytest.raises(WriteDenied):
        consume_write(WIN_ADDR, SVC, CHR, now=0)
    assert fake_msvcrt.held == {}
    arm(WIN_ADDR, now=0)  # and the next caller gets it
    assert [g.device for g in status(now=1)] == [WIN_ADDR.lower()]


def test_disarm_on_msvcrt(home, fake_msvcrt):
    arm(WIN_ADDR, now=0)
    disarm(WIN_ADDR)
    with pytest.raises(WriteDenied):
        consume_write(WIN_ADDR, SVC, CHR, now=1)


def test_no_lock_at_all_fails_closed(home, monkeypatch):
    monkeypatch.setattr(arm_module, "fcntl", None)
    monkeypatch.setattr(arm_module, "msvcrt", None)
    with pytest.raises(WriteDenied, match="cannot lock"):
        arm(WIN_ADDR, now=0)
    with pytest.raises(WriteDenied, match="cannot lock"):
        consume_write(WIN_ADDR, SVC, CHR, now=1)
    assert not (home / "arm.json").exists()  # nothing was granted


def test_rename_is_retried_while_windows_holds_the_file(home, monkeypatch, fake_msvcrt):
    real_replace = os.replace
    failures = iter([PermissionError(13, "in use"), PermissionError(13, "in use")])

    def flaky_replace(src, dst):
        error = next(failures, None)
        if error is not None:
            raise error
        real_replace(src, dst)

    monkeypatch.setattr(arm_module.os, "replace", flaky_replace)
    arm(WIN_ADDR, writes=3, now=0)
    assert live_grant(WIN_ADDR, now=1).writes_left == 3


def test_rename_gives_up_after_its_tries(home, monkeypatch, fake_msvcrt):
    def always_busy(src, dst):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(arm_module.os, "replace", always_busy)
    monkeypatch.setattr(arm_module, "_REPLACE_TRIES", 3)
    with pytest.raises(PermissionError):
        arm(WIN_ADDR, now=0)
    assert fake_msvcrt.held == {}


def test_rename_is_not_retried_off_windows(home, monkeypatch):
    if arm_module.fcntl is None:
        pytest.skip("needs fcntl")
    monkeypatch.setattr(arm_module, "msvcrt", None)
    calls = []

    def busy(src, dst):
        calls.append(dst)
        raise PermissionError(13, "denied")

    monkeypatch.setattr(arm_module.os, "replace", busy)
    with pytest.raises(PermissionError):
        arm(WIN_ADDR, now=0)
    assert len(calls) == 1


# -- importing on windows -----------------------------------------------------------

# runs in a fresh python where harald.arm finds no fcntl, as on windows. off windows a fake msvcrt is
# handed to harald.arm after the imports, not put in sys.modules: the stdlib takes any
# importable msvcrt to mean windows. it imports every module harald's ble path, cli
# and mcp server need, then arms and spends a write.
_IMPORT_CHECK = textwrap.dedent(
    """
    import sys, types

    sys.modules["fcntl"] = None  # import fcntl now raises ImportError
    import harald.arm

    # mcp's stdio transport imports fcntl off win32 itself, so give it back
    del sys.modules["fcntl"]
    import harald.ble, harald.btsock, harald.classic, harald.cli
    import harald.hints, harald.server

    assert harald.arm.fcntl is None
    if harald.arm.msvcrt is None:
        held = {}
        fake = types.SimpleNamespace(LK_UNLCK=0, LK_LOCK=1, LK_NBLCK=2)

        def locking(fd, mode, nbytes):
            if mode == fake.LK_UNLCK:
                held.pop(fd)
            elif held:
                raise OSError(36, "busy")
            else:
                held[fd] = True

        fake.locking = locking
        harald.arm.msvcrt = fake
    harald.arm.arm("AA:BB:CC:11:22:33", writes=1, now=0)
    left = harald.arm.consume_write("aa-bb-cc-11-22-33", "ffe0", "ffe1", now=1)
    assert left.writes_left == 0
    print("ok")
    """
)


def test_harald_imports_and_arms_without_fcntl(home):
    done = subprocess.run(
        [sys.executable, "-c", _IMPORT_CHECK],
        capture_output=True,
        text=True,
        env={**os.environ},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


# -- the hints ----------------------------------------------------------------------


@pytest.mark.usefixtures("on_windows")
def test_windows_hints_name_the_settings_app():
    assert hints.is_windows() is True
    assert hints.is_linux() is False
    assert hints.here() == "this computer"
    assert hints.machine() == "this computer"
    assert hints.bluetooth_off_message() == (
        "bluetooth is off or this computer has no bluetooth le adapter"
    )
    assert hints.bluetooth_off().startswith(
        "turn bluetooth on in settings > bluetooth & devices"
    )
    assert "let apps control device radios" in hints.permission()
    assert hints.pair(WIN_ADDR) == (
        "pair it in settings > bluetooth & devices > add device"
    )
    assert hints.pair_one() == "pair one in settings > bluetooth & devices > add device"
    assert hints.repair(WIN_ADDR) == (
        "remove it in settings > bluetooth & devices and pair it again"
    )
    assert "settings > bluetooth & devices" in hints.connect()
    assert "settings > bluetooth & devices" in hints.stuck()
    assert "settings > bluetooth & devices" in hints.timeout()


@pytest.mark.usefixtures("on_windows")
def test_windows_hints_name_no_mac_or_linux_command():
    texts = [
        hints.here(),
        hints.machine(),
        hints.bluetooth_off_message(),
        hints.bluetooth_off(),
        hints.permission(),
        hints.pair(WIN_ADDR),
        hints.pair_one(),
        hints.repair(WIN_ADDR),
        hints.connect(),
        hints.stuck(),
        hints.timeout(),
    ]
    for text in texts:
        for word in ("mac", "system settings", "bluetoothctl", "systemctl", "rfkill"):
            assert word not in text, (word, text)


@pytest.mark.usefixtures("on_windows")
def test_bluetooth_classic_stays_unsupported_on_windows():
    assert hints.unsupported_classic() == (
        "bluetooth classic needs macos or linux",
        "use a mac or a linux machine, or the bluetooth le tools",
    )


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_is_windows_only_on_win32(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    assert hints.is_windows() is False


# -- bleak's winrt errors -----------------------------------------------------------


@pytest.mark.usefixtures("on_windows")
@pytest.mark.parametrize(
    "exc",
    [
        BleakBluetoothNotAvailableError(
            "Bluetooth radio is not powered on. Turn on Bluetooth and try again.",
            BleakBluetoothNotAvailableReason.POWERED_OFF,
        ),
        BleakBluetoothNotAvailableError(
            "No Bluetooth adapter found",
            BleakBluetoothNotAvailableReason.NO_BLUETOOTH,
        ),
        BleakError("Failed to start scanner. Is Bluetooth turned on?"),
    ],
)
def test_winrt_radio_errors_say_turn_bluetooth_on(exc):
    friendly = ble._friendly_error(exc, None)
    assert isinstance(friendly, BluetoothUnavailable)
    assert str(friendly) == hints.bluetooth_off_message()
    assert friendly.hint == hints.bluetooth_off()


def test_winrt_unreachable_is_device_not_found(on_windows):
    friendly = ble._friendly_error(BleakError(UNREACHABLE), WIN_ADDR)
    assert isinstance(friendly, DeviceNotFound)
    assert str(friendly) == f"device {WIN_ADDR} not found"
    assert friendly.hint == ble.NOT_FOUND_HINT


def test_unreachable_is_left_alone_off_windows(on_mac):
    assert ble._friendly_error(BleakError(UNREACHABLE), WIN_ADDR) is None


def test_winrt_access_denied_on_a_characteristic_is_not_mapped(on_windows):
    # gatt access denied is about one characteristic, not the bluetooth permission
    failed = BleakError("Could not read characteristic handle 12: Access Denied")
    assert ble._friendly_error(failed, WIN_ADDR) is None


def test_no_bus_errors_pass_through_on_windows(on_windows):
    assert ble._friendly_error(FileNotFoundError(2, "missing"), None) is None
    assert ble._friendly_error(ConnectionRefusedError(), None) is None


# -- on a real windows --------------------------------------------------------------


@windows_only
def test_real_msvcrt_backs_the_gate():
    assert arm_module.fcntl is None
    assert arm_module.msvcrt is not None


@windows_only
def test_arm_state_is_shared_across_windows_processes(home):
    arm(WIN_ADDR, writes=3, now=0)
    code = (
        "from harald.arm import consume_write; "
        f"consume_write({WIN_ADDR!r}, {SVC!r}, {CHR!r}, now=1)"
    )
    for _ in range(2):
        subprocess.run([sys.executable, "-c", code], check=True, env={**os.environ})
    assert live_grant(WIN_ADDR, now=2).writes_left == 1


@windows_only
def test_concurrent_windows_processes_never_overspend(home):
    arm(WIN_ADDR, writes=4, now=0)
    code = textwrap.dedent(
        f"""
        from harald.arm import consume_write
        from harald.errors import WriteDenied
        try:
            consume_write({WIN_ADDR!r}, {SVC!r}, {CHR!r}, now=1)
            print("wrote")
        except WriteDenied:
            print("denied")
        """
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ},
        )
        for _ in range(8)
    ]
    outcomes = sorted(p.communicate(timeout=60)[0].strip() for p in procs)
    assert outcomes == ["denied"] * 4 + ["wrote"] * 4
    assert live_grant(WIN_ADDR, now=2) is None


def test_windows_lock_io_failure_is_not_retried_forever(fake_msvcrt, monkeypatch):
    def broken_handle(*args):
        raise OSError(9, "bad file descriptor")

    monkeypatch.setattr(fake_msvcrt, "locking", broken_handle)
    monkeypatch.setattr(
        arm_module.time, "sleep", lambda _: pytest.fail("retried I/O error")
    )
    with pytest.raises(OSError, match="bad file descriptor"):
        status()
