# hardware checklist

Use a device you own. Keep addresses, capture files and pairing data private.
For a report, include Harald version, OS, adapter, model, firmware and what you
observed after each step. Distinguish emulation from physical devices.

1. Run `harald doctor` and then `harald doctor --scan`. Confirm the scan completes.
2. In `harald tui`, find your device. Press Enter, check its services and compare
   the battery percentage with its display if available. Repeat after reconnecting.
3. For a standard environmental sensor, compare `harald drive environmental-sensor <address>`
   with its display. Record temperature, humidity and the difference.
4. On Linux with a paired Classic device, run `harald classic devices`, then
   `harald classic services <address>`. Record whether service discovery works
   after a disconnect. Windows supports BLE only.
5. Quit and check that the vendor app can reconnect. Share a [redacted report](https://github.com/k0nnect/harald/issues/new?template=device.md).

These checks require no write grant. The Linux backend has emulated coverage.
Physical Linux and Windows results are pending.
