# contributing a device

this is the command-line side of [CONTRIBUTING.md](../CONTRIBUTING.md): how to start
a `devices/<slug>/` entry, check it, and find entries already in the library. every
command here works offline. none of them touch a radio, and none of them run or
import a contributed `driver.py`.

## find what is there

```sh
harald devices                          # the whole library
harald devices lamp                     # entries whose text has "lamp"
harald devices rgb lamp                 # every word must appear, any case
harald devices --status wanted          # decoded, in progress (or in-progress), wanted
harald devices --transport classic      # ble or classic
harald devices ffe0 --status decoded    # search reads service uuids too
```

the search reads each entry's slug, name, vendor, summary, name hint and service
uuids. check here before you start, so two people don't decode the same gadget.

## start an entry

run this from a harald checkout, where `devices/` is:

```sh
uv run harald device init
```

in a terminal it asks for the slug, name, vendor, status, transport, key scope,
service uuids, name hint and summary, with defaults in brackets. every answer can be
a flag instead, and `--no-input` makes it fail rather than ask, for scripts:

```sh
uv run harald device init demo-lamp --name "demo lamp" --vendor "example co" \
  --status decoded --service-uuid ffe0 --name-hint DEMO --summary "rgb lamp" \
  --no-input
```

- short uuids such as `ffe0` expand on the bluetooth base uuid.
- a key is only accepted with `--key-scope app-wide` (or `--key-hex` alone, which
  implies it), and needs `--cipher`. a per-unit key is refused before anything is
  written. see the keys rule in CONTRIBUTING.md.
- when the playbook left `protocol.md` and `driver.py` in `harald-work/<slug>/`, init
  copies them over (`--from <folder>` picks another folder) and resets `ADDRESS_HINT`
  in the copy to `""`, so the driver finds any unit, not only yours. the originals are
  left alone.
- with no `protocol.md` to copy, init writes a skeleton whose `todo:` lines mark what
  is left to write. init never writes a placeholder `driver.py`.
- an existing entry is never overwritten without `--force`. `--root <folder>` writes
  somewhere other than `./devices`.

## validate

```sh
uv run harald device validate              # every entry in ./devices
uv run harald device validate demo-lamp    # one entry by slug
uv run harald device validate path/to/entry
```

errors, which fail the command (exit code 2):

- `device.toml` missing, not toml, a field of the wrong type, or a value outside the
  allowed ones (status, transport, key scope, cipher)
- the keys rule: a key whose scope is not `app-wide`; an app-wide scope without
  `key_hex`, or `key_hex` without `cipher`; a key that is not 16, 24 or 32 bytes of
  hex
- a service uuid that is not a full lowercase uuid
- a decoded entry without `protocol.md`, `driver.py`, or a service uuid (a ble gadget
  that does not advertise one may give a `name_hint` instead)
- a decoded entry whose files still have init's `todo:` lines
- a `driver.py` that does not compile, has no inline script metadata (`# /// script`),
  imports harald or uses a relative import, or sets `ADDRESS_HINT` to an address
- captures, vendor apps and key files in the entry folder (`.btsnoop`, `.pcap`,
  `.pklg`, `.log`, `.apk`, `.pem` and the like): they stay in `harald-work/`

warnings, which print but pass (`--strict` makes them errors):

- an unknown field in `device.toml`, often a typo
- no summary
- a bluetooth address in `protocol.md` or `driver.py` that is not an obvious
  placeholder such as `aa:bb:cc:11:22:33`
- a long hex string outside an app-wide `key_hex`, in case it is a per-unit key
- files other than the three an entry holds, or one over 512 kib

## test

```sh
uv run harald device test demo-lamp
```

`test` runs every `validate` check, then reads `driver.py` closely. it parses the
file with python's `ast` module and never imports or runs it, so testing a driver
from a pull request is safe.

- every import that is not in the standard library must be listed in the script
  metadata's `dependencies`, or `uv run` will fail on a clean machine
- an `if __name__ == "__main__":` guard, so the driver does nothing on import
- `SERVICE_UUID` must be one of `device.toml`'s `service_uuids`; a `NAME_HINT` that
  differs from `name_hint` is a warning
- a missing docstring or no `argparse` cli is a warning
- `eval`, `exec`, `os.system`, file deletion, `subprocess`, network modules and
  `pickle` are warnings: reviewers will ask what a bluetooth driver needs them for
- `protocol.md` without headings, or without each service uuid, is a warning

`test` is not a hardware test. CONTRIBUTING.md still asks you to run
`uv run harald drive <slug> <command>` against the real gadget, with values the vendor
app's capture never contained, before you open a pull request.

## the word `device`

`harald device <slug>` still shows one entry. `init`, `validate` and `test` in the
slug's place pick an action instead, so they can never be device slugs.
