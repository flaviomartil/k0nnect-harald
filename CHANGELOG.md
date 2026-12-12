# changelog

## 0.3.1 · 2026-12-12

- refreshed the explorer, dashboard labels and demo recording.
- simplified the quick start now that the explorer is available on pypi.

## 0.3.0 · 2026-12-12

- try three simulated devices with `harald demo`. use `--plain` in logs or scripts.
- inspect live ble advertisements, services, characteristics, battery levels and grant status in `harald tui`. the explorer never writes to the device.
- check local dependencies with `harald doctor`. radio access is opt-in via `--scan`.
- explore captures, session notes and the library in `harald dashboard [capture]`.
- search `harald devices`, start a contribution with `harald device init` and run offline checks with `harald device validate` and `harald device test`.
- try the in-progress environmental sensor reader. physical verification is pending.
- add experimental windows ble support. classic still requires macos or linux.

## 0.2.2 · 2026-11-02

added experimental linux support for ble and classic via bluez.

## 0.2.1 · 2026-11-02

added mcp registry packaging.
