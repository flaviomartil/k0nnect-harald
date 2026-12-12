"""Write gate: an agent may only write to a device the human armed with `harald arm`.

Grants live in `$HARALD_HOME/arm.json` (default `~/.harald/arm.json`) so the cli,
the mcp server and agent-written drivers in other processes all see the same budget.
Every read-modify-write holds an exclusive lock on the sibling `arm.lock`:
`fcntl.flock` on a mac or linux, `msvcrt.locking` on its first byte on windows. With
neither, the gate fails closed: nothing is armed and nothing is written.
"""

from __future__ import annotations

import errno
import json
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from harald.errors import WriteDenied

try:  # a mac or linux
    import fcntl
except ImportError:  # windows
    fcntl = None
try:  # windows
    import msvcrt
except ImportError:  # a mac or linux
    msvcrt = None

# how long windows waits between tries for a lock another process holds, and how many
# times it retries the rename that a virus scanner or indexer may briefly block
_LOCK_PAUSE = 0.05
_REPLACE_TRIES = 20

DFU_UUIDS: frozenset[str] = frozenset(
    {
        "00001530-1212-efde-1523-785feabcd123",  # nordic legacy dfu
        "0000fe59-0000-1000-8000-00805f9b34fb",  # nordic secure dfu
        "1d14d6ee-fd63-4fa1-bfa4-8f47b42119f0",  # silicon labs ota
        "f000ffc0-0451-4000-b000-000000000000",  # ti oad
        "8901dfa8-5c7e-4d8f-9f0c-c2b70683f5f0",  # airoha tooling: flash read/write
    }
)

_BASE_UUID_TAIL = "-0000-1000-8000-00805f9b34fb"
_HEX = frozenset("0123456789abcdef")
# six hex pairs joined by ":" or "-": a mac address, as bluetooth classic devices use
MAC_ADDRESS = re.compile(r"[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}", re.IGNORECASE)


@dataclass
class ArmGrant:
    device: str
    writes_left: int
    expires_at: float
    allow_dfu: bool

    def live(self, now: float) -> bool:
        return self.writes_left > 0 and now < self.expires_at


def state_path() -> Path:
    home = os.environ.get("HARALD_HOME") or "~/.harald"
    return Path(home).expanduser() / "arm.json"


def arm(
    device: str,
    writes: int = 50,
    minutes: int = 30,
    allow_dfu: bool = False,
    *,
    now: float | None = None,
) -> ArmGrant:
    """Grant `writes` writes to `device` for `minutes`, replacing any earlier grant."""
    now = _now(now)
    grant = ArmGrant(
        device=device_key(device),
        writes_left=writes,
        expires_at=now + minutes * 60,
        allow_dfu=allow_dfu,
    )
    with _locked_state(now) as grants:
        grants[grant.device] = grant
    return grant


def consume_write(
    device: str, service_uuid: str, char_uuid: str, *, now: float | None = None
) -> ArmGrant:
    """Spend one write from the device's budget, or raise WriteDenied."""
    now = _now(now)
    with _locked_state(now) as grants:
        grant = check_write(device, grants.get(device_key(device)), service_uuid)
        grant.writes_left -= 1
        return grant


def check_write(
    device: str, grant: ArmGrant | None, service_uuid: str | None = None
) -> ArmGrant:
    """Return `grant` if it lets `device` be written, or raise the WriteDenied it earns.

    The gate's one source of refusals: consume_write runs it on every write, and
    classic.send runs it before opening anything. With no `service_uuid`, only the
    lock is checked.
    """
    if grant is None:
        raise WriteDenied(
            f"writes to {device} are locked",
            hint=f"ask the human to run: harald arm {device} --writes 50 --minutes 30",
        )
    if (
        service_uuid is not None
        and normalize_uuid(service_uuid) in DFU_UUIDS
        and not grant.allow_dfu
    ):
        raise WriteDenied(
            "firmware-update service blocked",
            hint=f"only a human can allow this: harald arm {device} --allow-dfu",
        )
    return grant


def disarm(device: str) -> None:
    with _locked_state(_now(None)) as grants:
        grants.pop(device_key(device), None)


def status(*, now: float | None = None) -> list[ArmGrant]:
    """Return the grants that are still live (budget left and not expired)."""
    now = _now(now)
    with _locked_state(now) as grants:
        return list(grants.values())


def display_grant(device: str) -> ArmGrant | None:
    """Best-effort UI snapshot. Never use a snapshot to authorize a write."""
    grant = _load(state_path()).get(device_key(device))
    return grant if grant and grant.live(time.time()) else None


def live_grant(device: str, *, now: float | None = None) -> ArmGrant | None:
    """Return the device's live grant without spending from it, or None if unarmed."""
    now = _now(now)
    with _locked_state(now) as grants:
        return grants.get(device_key(device))


def device_key(device: str) -> str:
    """The key a device's grant is stored under.

    A mac address (bluetooth classic) becomes lowercase colon form, so
    `AA-BB-CC-11-22-33` and `aa:bb:cc:11:22:33` share one grant. Anything else, such
    as the uuid macos gives a ble device, is only lowercased, as in v0.1.
    """
    if MAC_ADDRESS.fullmatch(device):
        return device.lower().replace("-", ":")
    return device.lower()


def _now(now: float | None) -> float:
    return time.time() if now is None else now


def normalize_uuid(text: str) -> str:
    """Lowercase, and expand 16/32-bit short uuids to the bluetooth base uuid.

    The one uuid normalizer: the write gate's firmware-update check here and the
    classic channel rules in classic.py must judge uuids the same way.
    """
    uuid = text.strip().lower()
    if len(uuid) in (4, 8) and set(uuid) <= _HEX:
        return uuid.rjust(8, "0") + _BASE_UUID_TAIL
    return uuid


@contextmanager
def _locked_state(now: float) -> Iterator[dict[str, ArmGrant]]:
    """Yield the live grants under an exclusive lock; write them back on clean exit.

    Dead grants (expired or out of writes) are dropped on load, so callers only
    ever see live ones. A missing or unreadable state file means nothing is armed.
    """
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name("arm.lock"), "ab") as lock:
        _lock(lock)
        try:
            grants = {
                key: grant for key, grant in _load(path).items() if grant.live(now)
            }
            yield grants
            _save(path, grants)
        finally:
            _unlock(lock)


def _lock(lock) -> None:
    """Block until this process holds `lock` exclusively, or raise WriteDenied.

    windows locks a byte range from the file position, so both sides lock byte 0,
    which may lie past the end of the empty file. `LK_NBLCK` is retried here, since
    `LK_LOCK` gives up after ten seconds; flock waits as long as it must, and so does
    this.
    """
    if fcntl is not None:
        fcntl.flock(lock, fcntl.LOCK_EX)
    elif msvcrt is not None:
        while True:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError as exc:
                # Only retry contention. Fail closed on a bad handle or I/O failure.
                if exc.errno not in (
                    errno.EACCES,
                    errno.EAGAIN,
                    getattr(errno, "EDEADLK", 36),
                    36,
                ):
                    raise
                time.sleep(_LOCK_PAUSE)
    else:
        raise WriteDenied(
            "writes are locked: this platform cannot lock harald's arm state",
            hint="run harald on macos, linux or windows",
        )


def _unlock(lock) -> None:
    if fcntl is not None:
        fcntl.flock(lock, fcntl.LOCK_UN)
    elif msvcrt is not None:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _load(path: Path) -> dict[str, ArmGrant]:
    try:
        raw = json.loads(path.read_text())
        return {key: ArmGrant(**value) for key, value in raw.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _save(path: Path, grants: dict[str, ArmGrant]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({key: asdict(g) for key, g in grants.items()}, indent=2))
    _replace(tmp, path)


def _replace(tmp: Path, path: Path) -> None:
    """`os.replace`, retried briefly on windows, where a virus scanner or the search
    indexer may hold `path` open for a moment and the rename fails with
    PermissionError. Elsewhere the first failure is raised."""
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if msvcrt is None or attempt == _REPLACE_TRIES - 1:
                raise
            time.sleep(_LOCK_PAUSE)
