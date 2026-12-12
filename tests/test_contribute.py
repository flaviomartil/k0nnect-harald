"""harald device init/validate/test and harald devices search, all offline.

The cli wiring here mirrors what cli.py does with `contribute.register`, so these
tests do not depend on cli.py having been switched over yet.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

import pytest

from harald import contribute, library
from harald.errors import HaraldError, LibraryError

REPO = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "devices"
UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
KEY = "00112233445566778899aabbccddeeff"

GOOD_DRIVER = f'''# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak>=1", "cryptography>=44"]
# ///
"""drive a demo lamp.

    harald drive demo-lamp on
"""

import argparse

from bleak import BleakClient
from cryptography.hazmat.primitives.ciphers import Cipher

ADDRESS_HINT = ""
NAME_HINT = "DEMO"
SERVICE_UUID = "{UUID}"


def main() -> int:
    argparse.ArgumentParser().parse_args()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

GOOD_TOML = f'''name = "demo lamp"
vendor = "example co"
status = "decoded"
key_scope = "none"
service_uuids = ["{UUID}"]
name_hint = "DEMO"
summary = "rgb lamp"
'''

GOOD_PROTOCOL = f"# example co demo lamp\n\n## services\n\n- `{UUID}`\n"


def entry_with(tmp_path: Path, **changes: str | None) -> Path:
    files = {
        "device.toml": GOOD_TOML,
        "protocol.md": GOOD_PROTOCOL,
        "driver.py": GOOD_DRIVER,
    }
    files.update(changes)
    entry = tmp_path / "demo-lamp"
    entry.mkdir()
    for name, text in files.items():
        if text is not None:
            (entry / name).write_text(text)
    return entry


def messages(entry: Path, *, deep: bool = False) -> list[str]:
    return [f"{f.level}: {f.message}" for f in contribute.check_entry(entry, deep=deep)]


def errors(entry: Path, *, deep: bool = False) -> list[str]:
    return [m for m in messages(entry, deep=deep) if m.startswith("error")]


def build_parser(calls: list) -> argparse.ArgumentParser:
    """The two commands as cli.py builds them, with recording functions."""
    parser = argparse.ArgumentParser(prog="harald")
    sub = parser.add_subparsers(dest="command", required=True)
    devices = sub.add_parser("devices")
    device = sub.add_parser("device")

    def show_devices(args):
        calls.append(
            ("devices", [m.slug for m in contribute.filtered(args, root=FIXTURES)])
        )
        return 0

    def show_device(args):
        calls.append(("device", args.slug))
        return 0

    devices.set_defaults(func=show_devices)
    device.set_defaults(func=show_device)
    contribute.register(devices, device, show_devices, show_device)
    return parser


def run(argv: list[str], calls: list | None = None) -> int:
    calls = [] if calls is None else calls
    parser = build_parser(calls)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except HaraldError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
        return 2


@pytest.fixture
def no_terminal(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)


# --- harald devices [query] ----------------------------------------------------


def test_devices_without_filters_lists_everything():
    calls: list = []
    assert run(["devices"], calls) == 0
    assert calls == [("devices", ["demo-fan", "demo-lamp"])]


@pytest.mark.parametrize(
    ("argv", "slugs"),
    [
        (["devices", "lamp"], ["demo-lamp"]),
        (["devices", "RGB", "Lamp"], ["demo-lamp"]),  # every word, any case
        (["devices", "rgb", "fan"], []),
        (["devices", "ffe0"], ["demo-lamp"]),  # service uuids are searched
        (["devices", "example"], ["demo-fan", "demo-lamp"]),  # vendor
        (["devices", "--status", "wanted"], ["demo-fan"]),
        (["devices", "--status", "decoded", "fan"], []),
        (["devices", "--transport", "ble"], ["demo-fan", "demo-lamp"]),
        (["devices", "--transport", "classic"], []),
    ],
)
def test_devices_search_and_filters(argv, slugs):
    calls: list = []
    assert run(argv, calls) == 0
    assert calls == [("devices", slugs)]


def test_status_accepts_hyphenated_in_progress(tmp_path):
    entry = tmp_path / "half"
    entry.mkdir()
    (entry / "device.toml").write_text(
        'name = "half"\nvendor = "x"\nstatus = "in progress"\nkey_scope = "none"\n'
    )
    args = argparse.Namespace(query=[], transport=None, status="in-progress")
    assert [m.slug for m in contribute.filtered(args, root=tmp_path)] == ["half"]


def test_devices_rejects_an_unknown_status(capsys):
    with pytest.raises(SystemExit):
        build_parser([]).parse_args(["devices", "--status", "done"])
    assert "invalid choice" in capsys.readouterr().err


def test_filtered_tolerates_a_namespace_without_the_new_options():
    metas = contribute.filtered(argparse.Namespace(), root=FIXTURES)
    assert [m.slug for m in metas] == ["demo-fan", "demo-lamp"]


# --- harald device <slug> is preserved -----------------------------------------


def test_device_slug_still_shows_an_entry():
    calls: list = []
    assert run(["device", "demo-lamp"], calls) == 0
    assert calls == [("device", "demo-lamp")]


def test_device_slug_refuses_extra_arguments(capsys):
    calls: list = []
    assert run(["device", "demo-lamp", "extra"], calls) == 2
    assert calls == []
    assert "unexpected arguments: extra" in capsys.readouterr().err


def test_action_help_exits_cleanly(capsys):
    assert run(["device", "validate", "--help"]) == 0
    assert "never runs a driver" in capsys.readouterr().out


def test_action_usage_error_returns_2(capsys):
    assert run(["device", "init", "--status", "done"]) == 2
    assert "invalid choice" in capsys.readouterr().err


def test_actions_are_not_valid_slugs_in_the_library():
    # a library entry may never be called init, validate or test
    for slug in contribute.ACTIONS:
        assert not (REPO / "devices" / slug).exists()


# --- validate ------------------------------------------------------------------


def test_good_entry_has_no_findings(tmp_path):
    assert messages(entry_with(tmp_path), deep=True) == []


def test_the_shipped_library_passes_test():
    for meta in library.list_devices(root=REPO / "devices"):
        entry = REPO / "devices" / meta.slug
        assert contribute.check_entry(entry, deep=True) == [], meta.slug


def test_missing_device_toml(tmp_path):
    entry = entry_with(tmp_path, **{"device.toml": None})
    assert errors(entry) == ["error: missing device.toml"]


def test_toml_that_does_not_parse(tmp_path):
    entry = entry_with(tmp_path, **{"device.toml": "name = \n"})
    assert errors(entry)[0].startswith("error: device.toml does not parse")


def test_per_unit_key_is_an_error(tmp_path):
    toml = GOOD_TOML + f'key_hex = "{KEY}"\n'
    assert (
        "per-unit keys must not be published"
        in errors(entry_with(tmp_path, **{"device.toml": toml}))[0]
    )


def test_app_wide_needs_a_key_and_cipher(tmp_path):
    toml = GOOD_TOML.replace('"none"', '"app-wide"')
    assert "error: key_scope is app-wide but there is no key_hex" in errors(
        entry_with(tmp_path, **{"device.toml": toml})
    )


def test_key_must_be_an_aes_key(tmp_path):
    toml = (
        GOOD_TOML.replace('"none"', '"app-wide"')
        + 'key_hex = "0011"\ncipher = "aes-ecb"\n'
    )
    assert any(
        "key_hex has 2 bytes" in e
        for e in errors(entry_with(tmp_path, **{"device.toml": toml}))
    )


def test_bad_field_values_and_types(tmp_path):
    toml = GOOD_TOML.replace('status = "decoded"', 'status = "done"')
    assert (
        "unknown status: 'done'"
        in errors(entry_with(tmp_path, **{"device.toml": toml}))[0]
    )


def test_wrong_type_is_an_error(tmp_path):
    toml = GOOD_TOML.replace('name = "demo lamp"', "name = 3")
    assert errors(entry_with(tmp_path, **{"device.toml": toml})) == [
        "error: name must be a string"
    ]


def test_short_or_uppercase_uuid_is_an_error(tmp_path):
    toml = GOOD_TOML.replace(UUID, "FFE0")
    assert any(
        "not a full lowercase uuid" in e
        for e in errors(entry_with(tmp_path, **{"device.toml": toml}))
    )


def test_unknown_field_is_a_warning(tmp_path):
    entry = entry_with(tmp_path, **{"device.toml": GOOD_TOML + 'colour = "red"\n'})
    assert messages(entry) == ["warning: unknown field colour in device.toml"]


def test_decoded_needs_protocol_and_driver(tmp_path):
    entry = entry_with(tmp_path, **{"protocol.md": None, "driver.py": None})
    assert errors(entry) == [
        "error: a decoded entry needs protocol.md",
        "error: a decoded entry needs driver.py",
    ]


def test_wanted_may_be_device_toml_alone(tmp_path):
    toml = GOOD_TOML.replace('"decoded"', '"wanted"')
    entry = entry_with(
        tmp_path, **{"device.toml": toml, "protocol.md": None, "driver.py": None}
    )
    assert messages(entry, deep=True) == []


def test_captures_and_key_files_are_refused(tmp_path):
    entry = entry_with(tmp_path)
    (entry / "session.btsnoop").write_bytes(b"\0")
    (entry / "notes.txt").write_text("x")
    found = messages(entry)
    assert any(m.startswith("error: session.btsnoop does not belong") for m in found)
    assert "warning: unexpected file notes.txt" in found


def test_real_looking_address_is_flagged_but_placeholders_are_not(tmp_path):
    protocol = (
        GOOD_PROTOCOL + "\nseen on 4c:87:5d:12:9e:01, example aa:bb:cc:11:22:33\n"
    )
    found = messages(entry_with(tmp_path, **{"protocol.md": protocol}))
    assert len(found) == 1
    assert "4c:87:5d:12:9e:01" in found[0]


def test_long_hex_outside_an_app_wide_key_is_flagged(tmp_path):
    driver = GOOD_DRIVER.replace(
        'ADDRESS_HINT = ""', f'ADDRESS_HINT = ""\nKEY = "{KEY}"'
    )
    found = messages(entry_with(tmp_path, **{"driver.py": driver}))
    assert any("long hex string 001122334455" in m for m in found)


def test_todo_lines_block_a_decoded_entry(tmp_path):
    protocol = GOOD_PROTOCOL + "\ntodo: the commands\n"
    assert any(
        "todo: lines" in e
        for e in errors(entry_with(tmp_path, **{"protocol.md": protocol}))
    )


def test_driver_that_does_not_compile(tmp_path):
    entry = entry_with(tmp_path, **{"driver.py": "def broken(:\n"})
    assert errors(entry)[0].startswith("error: driver.py does not compile")


def test_compile_catches_more_than_parse(tmp_path):
    entry = entry_with(tmp_path, **{"driver.py": GOOD_DRIVER + "\nreturn 1\n"})
    assert errors(entry)[0].startswith("error: driver.py does not compile")


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('ADDRESS_HINT = ""', 'ADDRESS_HINT = "aa:bb:cc:11:22:33"', "ADDRESS_HINT is"),
        ("import argparse\n", "import argparse\nimport harald\n", "imports harald"),
        ("import argparse\n", "import argparse\nfrom . import x\n", "relative import"),
        ("# /// script\n", "", "no inline script metadata"),
    ],
)
def test_driver_shape_errors(tmp_path, old, new, expected):
    entry = entry_with(tmp_path, **{"driver.py": GOOD_DRIVER.replace(old, new)})
    assert any(expected in e for e in errors(entry)), messages(entry)


def test_validate_never_runs_the_driver(tmp_path):
    marker = tmp_path / "ran"
    driver = GOOD_DRIVER.replace(
        "import argparse\n",
        f"import argparse\nopen({str(marker)!r}, 'w').write('x')\n",
    )
    entry = entry_with(tmp_path, **{"driver.py": driver})
    contribute.check_entry(entry, deep=True)
    assert run(["device", "test", str(entry)]) == 0
    assert not marker.exists()


# --- test (deep) -----------------------------------------------------------------


def test_undeclared_import_is_an_error(tmp_path):
    driver = GOOD_DRIVER.replace("import argparse\n", "import argparse\nimport numpy\n")
    entry = entry_with(tmp_path, **{"driver.py": driver})
    assert errors(entry) == []  # validate does not read imports
    expected = (
        "error: driver.py imports numpy but its script metadata does not list it in "
        "dependencies"
    )
    assert errors(entry, deep=True) == [expected]


def test_aliased_distributions_count_as_declared(tmp_path):
    driver = GOOD_DRIVER.replace(
        '"cryptography>=44"]',
        '"cryptography>=44", "pyobjc-framework-IOBluetooth>=11; sys_platform == \'darwin\'"]',
    ).replace("import argparse\n", "import argparse\nimport objc\n")
    assert errors(entry_with(tmp_path, **{"driver.py": driver}), deep=True) == []


def test_missing_main_guard_is_an_error(tmp_path):
    driver = GOOD_DRIVER.replace(
        'if __name__ == "__main__":\n    raise SystemExit(main())\n', "main()\n"
    )
    assert any(
        "no if __name__" in e
        for e in errors(entry_with(tmp_path, **{"driver.py": driver}), deep=True)
    )


def test_service_uuid_must_match_device_toml(tmp_path):
    driver = GOOD_DRIVER.replace(
        f'SERVICE_UUID = "{UUID}"',
        'SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"',
    )
    assert any(
        "SERVICE_UUID" in e
        for e in errors(entry_with(tmp_path, **{"driver.py": driver}), deep=True)
    )


def test_risky_calls_are_flagged_for_review(tmp_path):
    driver = GOOD_DRIVER.replace(
        "    return 0\n", "    import subprocess\n    eval('1')\n    return 0\n", 1
    )
    found = messages(entry_with(tmp_path, **{"driver.py": driver}), deep=True)
    assert any("imports subprocess" in m for m in found)
    assert any(m.startswith("warning: driver.py calls eval") for m in found)


def test_protocol_should_mention_the_service_uuid(tmp_path):
    entry = entry_with(tmp_path, **{"protocol.md": "# demo\n\nno uuids here\n"})
    assert messages(entry, deep=True) == [
        f"warning: protocol.md does not mention the service uuid {UUID}"
    ]


# --- the validate and test commands ---------------------------------------------


def test_validate_command_reports_and_exits_2(tmp_path, capsys):
    lib = tmp_path / "lib"
    lib.mkdir()
    entry_with(lib, **{"driver.py": None})
    assert run(["device", "validate", "--root", str(lib)]) == 2
    out, err = capsys.readouterr()
    assert "demo-lamp: error: a decoded entry needs driver.py" in out
    assert "validated 1 entry: 1 error, 0 warnings" in out
    assert "error: 1 problem to fix" in err


def test_validate_command_passes_with_warnings(tmp_path, capsys):
    entry_with(tmp_path, **{"device.toml": GOOD_TOML + "extra = 1\n"})
    assert run(["device", "validate", "demo-lamp", "--root", str(tmp_path)]) == 0
    assert "0 errors, 1 warning" in capsys.readouterr().out


def test_strict_turns_warnings_into_errors(tmp_path):
    entry_with(tmp_path, **{"device.toml": GOOD_TOML + "extra = 1\n"})
    assert (
        run(["device", "validate", "demo-lamp", "--strict", "--root", str(tmp_path)])
        == 2
    )


def test_test_command_takes_a_folder(tmp_path, capsys):
    entry = entry_with(tmp_path)
    assert run(["device", "test", str(entry)]) == 0
    assert "tested 1 entry: 0 errors, 0 warnings" in capsys.readouterr().out


def test_unknown_slug_points_at_init(tmp_path, capsys):
    assert run(["device", "validate", "nope", "--root", str(tmp_path)]) == 2
    assert "harald device init nope" in capsys.readouterr().err


def test_bad_slug_is_refused(tmp_path, capsys):
    assert run(["device", "validate", "Bad_Slug", "--root", str(tmp_path)]) == 2
    assert "invalid device slug" in capsys.readouterr().err


# --- init ------------------------------------------------------------------------


def test_init_from_flags_writes_a_valid_wanted_entry(
    tmp_path, monkeypatch, no_terminal, capsys
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "devices").mkdir()
    argv = [
        "device",
        "init",
        "demo-fan",
        "--name",
        "demo fan",
        "--vendor",
        "example co",
        "--service-uuid",
        "ffe0",
        "--summary",
        "a desk fan",
        "--no-input",
    ]
    assert run(argv) == 0
    entry = tmp_path / "devices" / "demo-fan"
    meta = library.load_device("demo-fan", root=tmp_path / "devices")
    assert (meta.status, meta.transport, meta.key_scope) == ("wanted", "ble", "none")
    assert meta.service_uuids == [UUID]
    assert "transport" not in (entry / "device.toml").read_text()
    assert (entry / "protocol.md").is_file()
    assert not (entry / "driver.py").exists()
    # the skeleton's todo lines are only warnings for a wanted entry
    assert errors(entry, deep=True) == []
    assert any("todo: lines" in m for m in messages(entry))
    assert "next: harald device validate demo-fan" in capsys.readouterr().out


def test_init_without_input_names_what_is_missing(
    tmp_path, monkeypatch, no_terminal, capsys
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "devices").mkdir()
    assert run(["device", "init", "demo-fan", "--no-input"]) == 2
    assert "missing name" in capsys.readouterr().err
    assert not (tmp_path / "devices" / "demo-fan").exists()


def test_init_needs_a_library_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run(["device", "init", "x", "--no-input"]) == 2
    assert "no library folder at devices" in capsys.readouterr().err


def test_init_refuses_a_per_unit_key(tmp_path, capsys):
    argv = [
        "device",
        "init",
        "leaky",
        "--root",
        str(tmp_path),
        "--name",
        "l",
        "--vendor",
        "v",
        "--key-scope",
        "none",
        "--key-hex",
        KEY,
        "--no-input",
    ]
    assert run(argv) == 2
    assert "per-unit keys must not be published" in capsys.readouterr().err
    assert not (tmp_path / "leaky").exists()


def test_init_writes_an_app_wide_key(tmp_path):
    argv = [
        "device",
        "init",
        "lamp",
        "--root",
        str(tmp_path),
        "--name",
        "l",
        "--vendor",
        "v",
        "--key-hex",
        KEY,
        "--cipher",
        "aes-ecb",
        "--no-input",
    ]
    assert run(argv) == 0
    meta = library.load_device("lamp", root=tmp_path)
    assert (meta.key_scope, meta.key_hex, meta.cipher) == ("app-wide", KEY, "aes-ecb")


def test_init_refuses_to_overwrite(tmp_path, capsys):
    entry_with(tmp_path)
    argv = [
        "device",
        "init",
        "demo-lamp",
        "--root",
        str(tmp_path),
        "--name",
        "x",
        "--vendor",
        "y",
        "--no-input",
    ]
    assert run(argv) == 2
    assert "already has a device.toml" in capsys.readouterr().err
    assert (tmp_path / "demo-lamp" / "device.toml").read_text() == GOOD_TOML


def test_init_copies_the_workspace_and_clears_the_address(
    tmp_path, monkeypatch, no_terminal, capsys
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "devices").mkdir()
    work = tmp_path / "harald-work" / "demo-lamp"
    work.mkdir(parents=True)
    (work / "protocol.md").write_text(GOOD_PROTOCOL)
    (work / "driver.py").write_text(
        GOOD_DRIVER.replace('ADDRESS_HINT = ""', 'ADDRESS_HINT = "4c:87:5d:12:9e:01"')
    )
    argv = [
        "device",
        "init",
        "demo-lamp",
        "--name",
        "demo lamp",
        "--vendor",
        "example co",
        "--status",
        "decoded",
        "--service-uuid",
        UUID,
        "--name-hint",
        "DEMO",
        "--summary",
        "rgb lamp",
    ]
    assert run(argv) == 0
    out = capsys.readouterr().out
    assert "cleared ADDRESS_HINT" in out
    entry = tmp_path / "devices" / "demo-lamp"
    assert 'ADDRESS_HINT = ""' in (entry / "driver.py").read_text()
    assert (work / "driver.py").read_text().count(
        "4c:87"
    ) == 1  # the source is untouched
    assert messages(entry, deep=True) == []


def test_init_wizard_asks_and_retries(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    answers = iter(
        [
            "Bad Slug",
            "demo-fan",  # slug, retried
            "demo fan",
            "example co",  # name, vendor
            "done",
            "in-progress",  # status, retried
            "",  # transport: default ble
            "",  # key scope: default none
            "nope",
            "ffe0",  # service uuids, retried
            "",  # name hint
            "a desk fan",
        ]
    )
    prompts: list[str] = []

    def fake_input(prompt=""):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr("builtins.input", fake_input)
    assert run(["device", "init", "--root", str(tmp_path)]) == 0
    meta = library.load_device("demo-fan", root=tmp_path)
    assert meta.status == "in progress"
    assert meta.service_uuids == [UUID]
    assert meta.summary == "a desk fan"
    assert "invalid device slug" in capsys.readouterr().out
    assert any(p.startswith("transport") and "[ble]" in p for p in prompts)


def test_init_stops_cleanly_on_eof(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)

    def eof(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    lib = tmp_path / "lib"
    lib.mkdir()
    assert run(["device", "init", "--root", str(lib)]) == 2
    assert "init stopped" in capsys.readouterr().err
    assert list(lib.iterdir()) == []


def test_render_toml_round_trips_quotes():
    data = {
        "name": 'say "hi"\\',
        "vendor": "v",
        "status": "wanted",
        "key_scope": "none",
    }
    assert tomllib.loads(contribute.render_toml(data))["name"] == 'say "hi"\\'


def test_messages_are_lowercase_errors():
    # the cli's rule: messages are lowercase; spot-check the ones raised here
    with pytest.raises(LibraryError) as e:
        contribute._uuid("zz")
    assert e.value.message == e.value.message.lower()
