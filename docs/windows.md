# windows

windows support is experimental: bluetooth le only, checked on github's windows
runners without a radio, and not yet on real hardware. if you run it on windows, tell
us how it went in an issue.

## what works

- `harald scan`, `connect`, `read` and `write`, and the mcp server's bluetooth le
  tools. bleak talks to windows' own bluetooth stack (winrt); nothing else is needed.
- the write gate. `harald arm`, `disarm` and `status` work as on a mac or linux, and
  grants live in `%USERPROFILE%\.harald\arm.json` unless `HARALD_HOME` says otherwise.
- the device library, `harald apk`, phone captures and the agent playbook, which
  never touch the radio.

## what does not

- bluetooth classic (`harald classic ...`). harald's classic backends are
  IOBluetooth on a mac and bluez sockets on linux; windows has neither, so the classic
  commands say `bluetooth classic needs macos or linux` and stop.
- drivers generated from the classic template, for the same reason.

## install

```
uv tool install git+https://github.com/k0nnect/harald@v0.3.0
harald --version
```

you need windows 10 version 16299 (fall creators update) or later, and a bluetooth
adapter that does bluetooth le. most laptops have one. a usb dongle works if windows
lists it under bluetooth in device manager.

## addresses

windows names a ble device by its mac address, as linux does, so `scan` prints
`AA:BB:CC:11:22:33` where a mac prints a uuid. `AA-BB-CC-11-22-33` and
`aa:bb:cc:11:22:33` are the same device to the write gate: arming one form arms all of
them.

## when it goes wrong

| harald says | what to do |
| --- | --- |
| bluetooth is off or this computer has no bluetooth le adapter | turn bluetooth on in settings > bluetooth & devices. airplane mode turns it off. if there is no bluetooth switch at all, the adapter is missing, disabled in device manager, or does not do bluetooth le |
| device ... not found | windows reports a gadget it cannot reach as unreachable, and harald reads that as not found. move closer, and close the vendor app on your phone: most gadgets take one connection at a time |

a gatt "access denied" on one characteristic is not mapped to a hint. it usually
means the characteristic needs pairing or encryption, so pair the gadget in settings >
bluetooth & devices > add device, then try again.

## how the write gate locks on windows

every change to `arm.json` happens under an exclusive lock on the `arm.lock` file
beside it, so the cli, the mcp server and a driver in another process share one
budget and never spend the same write twice. on a mac and linux that lock is
`fcntl.flock`. on windows it is `msvcrt.locking` on the lock file's first byte,
retried until the process holding it lets go, as `flock` waits. if python offers
neither, the gate fails closed: `arm` and every write are refused, and nothing is
written.

the grants are saved by writing `arm.json.tmp` and renaming it over `arm.json`. a
virus scanner or the search indexer may hold `arm.json` open for a moment, and windows
then refuses the rename; harald retries it for about a second before it gives up.

## what ci checks

`.github/workflows/windows.yml` runs on `windows-latest` with python 3.11 and 3.13.
it installs from `uv.lock`, runs `tests/test_windows.py`, `test_arm.py`,
`test_hints.py` and `test_ble.py`, imports the cli and the mcp server, and runs the
cli commands that need no radio. `tests/test_windows.py` holds three tests that run
only there: the real `msvcrt` backs the gate, a grant is shared across processes, and
eight processes racing for four writes spend exactly four.

no workflow touches a radio. the first scan on real windows hardware is still to come.
