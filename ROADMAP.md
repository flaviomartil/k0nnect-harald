# roadmap

[0.3.0](CHANGELOG.md) brings the first explorer, dashboard, windows ble support
and device contribution tools together. future milestones depend on user reports.

## 0.4 · device coverage

verify the environmental reader on a physical sensor. collect reports for plant
monitors, lights, led strips and speakers. add a driver only when someone can
document the protocol and verify the results on hardware they own.

## 0.5 · platform validation

record adapter, os, library and firmware versions for linux ble and classic and
windows ble. check discovery, reconnects and clean disconnects on physical devices.
keep experimental status until those checks are reproducible.

## 0.6 · capture analysis

compare two sessions side by side and export selected events with identifiers
removed. keep captures on the user's computer.

## 1.0 · stable interfaces

define and test compatibility guarantees for cli output, mcp tools and device
metadata. publish a migration guide before making breaking changes.

## starter tasks

- [verify the temperature reader](https://github.com/k0nnect/harald/issues/new?template=device.md) against the display on your own ble sensor. include units and rounding.
- [report a platform test](https://github.com/k0nnect/harald/issues/new?template=device.md) using the [hardware checklist](docs/hardware.md).
- [check a small terminal](https://github.com/k0nnect/harald/issues/new?template=bug.md). run the offline demo at 80 by 24, navigate all three devices and report any clipped text.
