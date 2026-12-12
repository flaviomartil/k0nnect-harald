# changelog

## 0.3.0 · 2026-12-12

- Try three simulated devices with `harald demo`. Use `--plain` in logs or scripts.
- Inspect live BLE advertisements, services, characteristics, battery levels and grant status in `harald tui`. The explorer never writes to the device.
- Check local dependencies with `harald doctor`. Radio access is opt-in via `--scan`.
- Explore captures, session notes and the library in `harald dashboard [capture]`.
- Search `harald devices`, start a contribution with `harald device init` and run offline checks with `harald device validate` and `harald device test`.
- Try the in-progress environmental sensor reader. Physical verification is pending.
- Add experimental Windows BLE support. Classic still requires macOS or Linux.

## 0.2.2 · 2026-11-02

Added experimental Linux support for BLE and Classic via BlueZ.

## 0.2.1 · 2026-11-02

Added MCP registry packaging.
