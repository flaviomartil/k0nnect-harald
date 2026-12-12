# hardware checklist

use a device you own. keep addresses, capture files and pairing data private.
for a report, include harald version, os, adapter, model, firmware and what you
observed after each step. distinguish emulation from physical devices.

1. run `harald doctor` and then `harald doctor --scan`. confirm the scan completes.
2. in `harald tui`, find your device. press enter, check its services and compare
   the battery percentage with its display if available. repeat after reconnecting.
3. for a standard environmental sensor, compare `harald drive environmental-sensor <address>`
   with its display. record temperature, humidity and the difference.
4. on linux with a paired classic device, run `harald classic devices`, then
   `harald classic services <address>`. record whether service discovery works
   after a disconnect. windows supports ble only.
5. quit and check that the vendor app can reconnect. share a [redacted report](https://github.com/k0nnect/harald/issues/new?template=device.md).

these checks require no write grant. the linux backend has emulated coverage.
physical linux and windows results are pending.
