# environmental sensing

This reader targets the standard BLE Environmental Sensing Service (0000181a-0000-1000-8000-00805f9b34fb).
It has synthetic tests and still needs a hardware report. A proprietary
temperature beacon that only broadcasts manufacturer data will not work.

Use `harald scan`, then `harald drive environmental-sensor <address>` with
the address or macOS UUID of your own sensor. It connects once, reads each
supported characteristic and disconnects. It never sends writes.

| Characteristic | Little-endian representation | Example |
| --- | --- | --- |
| Temperature (2a6e) | signed 16-bit hundredths of a degree Celsius | 66 08 = 21.50 °C |
| Humidity (2a6f) | unsigned 16-bit hundredths of a percent | 94 11 = 45.00% |

Values outside the physical range and malformed readings are discarded.
If several probes exist, the handle identifies the source.

See the Bluetooth SIG [Assigned Numbers](https://www.bluetooth.com/specifications/assigned-numbers/)
and [GATT Specification Supplement](https://www.bluetooth.com/specifications/gss/).
