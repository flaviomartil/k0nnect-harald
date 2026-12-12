# roadmap

[0.3.0](CHANGELOG.md) brings the first explorer, dashboard, Windows BLE support
and device contribution tools together. Future milestones depend on user reports.

## 0.4 · device coverage

Verify the environmental reader on a physical sensor. Collect reports for plant
monitors, lights, LED strips and speakers. Add a driver only when someone can
document the protocol and verify the results on hardware they own.

## 0.5 · platform validation

Record adapter, OS, library and firmware versions for Linux BLE and Classic and
Windows BLE. Check discovery, reconnects and clean disconnects on physical devices.
Keep experimental status until those checks are reproducible.

## 0.6 · capture analysis

Compare two sessions side by side and export selected events with identifiers
removed. Keep captures on the user's computer.

## 1.0 · stable interfaces

Define and test compatibility guarantees for CLI output, MCP tools and device
metadata. Publish a migration guide before making breaking changes.

## starter tasks

- [Verify the temperature reader](https://github.com/k0nnect/harald/issues/new?template=device.md) against the display on your own BLE sensor. Include units and rounding.
- [Report a platform test](https://github.com/k0nnect/harald/issues/new?template=device.md) using the [hardware checklist](docs/hardware.md).
- [Check a small terminal](https://github.com/k0nnect/harald/issues/new?template=bug.md). Run the offline demo at 80 by 24, navigate all three devices and report any clipped text.
