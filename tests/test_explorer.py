import asyncio
import json
import runpy
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fakes import FakeChar, FakeClient, FakeService
from textual.widgets import Static

from harald import arm, ble, cli, explorer
from harald.tui import Explorer


def test_offline_cli(monkeypatch, capsys):
    scan = AsyncMock()
    monkeypatch.setattr(ble, "scan", scan)
    assert cli.main(["doctor", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[-1]["status"] == "skip"
    assert cli.main(["demo", "--plain"]) == 0
    out = capsys.readouterr().out
    assert "dBm" in out
    assert out.replace("dBm", "").islower()
    assert "greenhouse" in out and "87%" in out
    scan.assert_not_called()
    scan.side_effect = OSError("offline")
    assert cli.main(["doctor", "--scan"]) == 1
    assert "offline" in capsys.readouterr().out
    scan.assert_awaited_once_with(3)


async def test_walkthrough(monkeypatch, harald_home):
    scan = AsyncMock()
    session = Mock()
    monkeypatch.setattr(ble, "scan", scan)
    monkeypatch.setattr(ble, "Session", session)
    app = Explorer(demo=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("down", "enter")
        await app.workers.wait_for_complete()
        for widget in ("brand", "guide", "name", "grant", "details"):
            assert str(app.query_one(f"#{widget}", Static).content).islower()
        assert app.snapshots["demo-02"].battery == 64
        assert "64%" in str(app.query_one("#details", Static).content)
        await pilot.resize_terminal(58, 21)
        await pilot.press("a", "r")
        await app.workers.wait_for_complete()
        assert app.auto and app.selected.address == "demo-02"
        assert app.selected.rssi == -63
        assert app.query_one("#panel").size.height > 0
    scan.assert_not_called()
    session.assert_not_called()
    assert not list(harald_home.iterdir())


async def test_scan_failure_and_retry(monkeypatch):
    scan = AsyncMock(side_effect=[OSError("radio off"), [explorer.SAMPLES[0][0]], []])
    monkeypatch.setattr(ble, "scan", scan)
    app = Explorer()
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        assert "radio off" in str(app.query_one("#guide", Static).content)
        arm.arm("demo-01", writes=2)
        await pilot.press("r")
        await app.workers.wait_for_complete()
        assert "2 writes" in str(app.query_one("#grant", Static).content)
        await pilot.press("r")
        await app.workers.wait_for_complete()
        assert app.selected is None


@pytest.mark.parametrize(
    "data,expected",
    [(b"\x00", 0), (b"\x64", 100), (b"\xff", None), (b"", None), (None, None)],
)
async def test_inspection_closes(monkeypatch, data, expected):
    FakeClient.reset(
        services=[
            FakeService(
                arm.normalize_uuid("180f"), [FakeChar(explorer.BATTERY, 1, ["read"])]
            )
        ],
        reads={explorer.BATTERY: data} if data is not None else {},
    )
    session = ble.Session("abc", client_cls=FakeClient)
    monkeypatch.setattr(ble, "Session", lambda _: session)
    snapshot = await explorer.inspect("abc")
    assert snapshot.battery == expected
    assert not session._client.connected and not FakeClient.writes


async def test_cancel_during_services(monkeypatch):
    session = AsyncMock()
    started = asyncio.Event()

    async def block():
        started.set()
        await asyncio.Event().wait()

    session.services.side_effect = block
    monkeypatch.setattr(ble, "Session", lambda _: session)
    task = asyncio.create_task(explorer.inspect("abc"))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    session.close.assert_awaited_once()


def test_environmental_formats():
    driver = runpy.run_path(
        str(Path(__file__).parents[1] / "devices/environmental-sensor/driver.py")
    )
    decode = driver["decode"]
    temp, humidity = driver["TEMPERATURE"], driver["HUMIDITY"]
    assert decode(temp, bytes.fromhex("6608")) == "temperature 21.50 °C"
    assert decode(temp, bytes.fromhex("38ff")) == "temperature -2.00 °C"
    assert decode(humidity, bytes.fromhex("9411")) == "humidity 45.00%"
    assert decode(temp, b"\x00\x80") is None
    assert decode(humidity, b"\xff\xff") is None
    assert decode(temp, b"") is None
