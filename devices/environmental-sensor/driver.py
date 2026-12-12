# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak>=3.0"]
# ///
"""Read a standard BLE environmental sensor by explicit address."""

import argparse
import asyncio

from bleak import BleakClient
from bleak.exc import BleakError
from bleak.uuids import normalize_uuid_str

ADDRESS_HINT = ""
NAME_HINT = ""
SERVICE = normalize_uuid_str("181a")
TEMPERATURE = normalize_uuid_str("2a6e")
HUMIDITY = normalize_uuid_str("2a6f")


def decode(uuid, raw):
    if len(raw) != 2:
        return None
    value = int.from_bytes(raw, "little", signed=uuid == TEMPERATURE)
    if uuid == TEMPERATURE and value >= -27315:
        return f"temperature {value / 100:.2f} °C"
    if uuid == HUMIDITY and value <= 10000:
        return f"humidity {value / 100:.2f}%"
    return None


async def read(address):
    readings = []
    async with BleakClient(address) as client:
        for service in client.services:
            if service.uuid != SERVICE:
                continue
            for char in service.characteristics:
                if char.uuid in (TEMPERATURE, HUMIDITY) and "read" in char.properties:
                    value = decode(char.uuid, await client.read_gatt_char(char))
                    if value:
                        readings.append(f"0x{char.handle:04x}  {value}")
    return readings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", help="device address or UUID from harald scan")
    args = parser.parse_args()
    try:
        readings = asyncio.run(read(args.address))
    except (BleakError, OSError, ValueError) as exc:
        parser.error(str(exc) or type(exc).__name__)
    if not readings:
        parser.error("no readable standard temperature or humidity values")
    print(*readings, sep="\n")


if __name__ == "__main__":
    main()
