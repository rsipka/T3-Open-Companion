# T3 Open Companion

Plot live power measurements, compare sensor readings and save sessions from an ATORCH T3 running [open firmware v0.6.1](https://github.com/ksstech/ate-atorch-t3-open/tree/v0.6.1) or an XT369P or B50 running its model-specific experimental open firmware. Companion runs locally. Direct Bluetooth needs no account, internet connection or gateway.

**Companion v0.7.6** · Python 3.11–3.12 · Linux, Windows and macOS

[Quick start](#quick-start) · [Connect a meter](#connect-a-meter) · [User guide](docs/guide.md) · [Advanced tools](docs/advanced.md) · [Build and test](docs/development.md)

![Simulator dashboard with six electrical readings and linked voltage and signed current traces over 30 seconds](docs/dashboard.png)

*The simulator shows negative current intentionally. Companion preserves the sign reported by the meter. It never zeroes current automatically. A [polarity warning](docs/guide.md#current-polarity) flags uncertain signs in the app and CSV exports.*

## Quick start

[GitHub Releases](https://github.com/rsipka/T3-Open-Companion/releases) provides packages for tagged versions. The first release (v0.7.3) offers x86-64 binaries. For ARM64 builds, choose `arm64` on Windows and Debian or `aarch64` for other Linux packages. On Windows, extract the entire portable ZIP and run `T3-Companion\T3-Companion.exe`. Keep the adjacent `_internal` folder. Python is bundled. Downloads are unsigned. Compare the package hash with `SHA256SUMS` before running it.

For Linux x86-64 and ARM64, see [AppImage, DEB, RPM and Flatpak builds](docs/development.md#linux-packages) for installation and local verification.

### Upgrading a Python installation to v0.7.3 or later

The Python distribution changed from `atorch-t3-companion` to `t3-open-companion`. Both names share the `companion` module and `t3-companion` launcher. Removing the old distribution after installing the new one can break the launcher or remove shared files. Packaged desktop apps need no migration.

Use a fresh virtual environment in a new directory, or activate your existing environment and run these commands from the updated repository root **in this order**. If both distributions are already installed, the same steps reinstall the new one and restore the launcher.

```sh
python -m pip uninstall atorch-t3-companion
python -m pip install -e .
python -m companion --version
```

### New Python installation

Use the simulator to explore the app without a meter. You'll need Git, a desktop session and Python 3.11 or 3.12.

```sh
git clone https://github.com/rsipka/T3-Open-Companion.git
cd T3-Open-Companion
```

**Linux and macOS**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m companion --demo
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m companion --demo
```

Use `python -m companion --demo-xt369p` to try the XT369P or `python -m companion --demo-b50` for the B50. Remove `--demo` to open the connection screen. If you already built the Linux bundle, run `./dist/T3-Companion/T3-Companion` from the project directory.

Click the **version badge** beside the app name to see the application version, target firmware, connected instrument and runtime. **Copy version info** excludes the instrument identifier. For the CLI, run `python -m companion --version` in the activated environment.

## Connect a meter

| Connection | How to connect |
| --- | --- |
| Bluetooth LE | Companion scans on startup and when you select **Bluetooth LE**. Choose the meter and click **Connect**. Use **Scan** to refresh. Linux uses BlueZ. On macOS, grant Bluetooth access to the app or terminal. |
| Raspberry Pi gateway | Choose **TCP gateway**, enter the host and port (default `5026`), then connect. The [gateway](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/pi-gateway.md) uses plaintext TCP and accepts one client. Use a trusted network. |
| Simulator | Select **Simulator**, choose **T3**, **XT369P** or **B50**, then click **Connect** or launch with `--demo`. Settings and recordings on the simulated device reset on reconnect. Files exported to your computer remain there. |
| USB serial | Experimental, enabled with `--usb-scpi` for compatible bridges or development firmware. **The side HID port on v0.6.1 cannot stream measurements.** See [USB requirements](docs/usb.md). |

Companion targets the open SCPI firmware. The original factory binary protocol is unsupported.

### Which meter is connected?

Companion reads `*IDN?` on every connection and shows the reply in the header. The simulator selector only affects simulated sessions.

| Open firmware | BLE name | USB D+ and D− | Default current deadband |
| --- | --- | --- | --- |
| T3 v0.6.1 | `T3_MTR` | Available | 1 mA |
| XT369P development branch | `XT_MTR` | Disabled in graphs, blank in CSV | 2 mA |
| B50 development branch | `B50_MTR` | Disabled in graphs, blank in CSV | 1 mA |

For XT369P, use direct BLE first. The branch's Pi gateway still expects a T3 identity during resynchronization. XT369P support was tested with simulated replies based on firmware commit `a853b59`. Physical hardware and recovery remain unverified. [Firmware precautions](docs/advanced.md#firmware) apply to all models.

**B50** support follows `feat/b50-support` at `c0d845d`. Use direct BLE and the B50 build only. The meter has two keys and no touchscreen. See [B50 controls and raw traces](docs/guide.md#b50-controls-and-raw-traces). Companion does not treat the D5P or B369 as a B50.

## Try a measurement session

1. In **Live**, choose up to nine linked graphs and select a channel for each. Start with voltage and current. Add power to see how they relate.
2. Select **Freeze** to inspect a time range. Zoom with the wheel, drag to pan and hover to read individual samples. Acquisition and CSV recording continue while the view is frozen.
3. Choose **Export** for a PNG or the visible samples as CSV. Use **Record CSV** for a continuous session. Choose a new filename to avoid overwriting existing files.
4. Open **Sensors** for ripple, pressure, altitude, motion, vibration, sound spectrum and session peaks. Extra queries take time. Graphs use individual reply times and CSV includes offsets.

## More tools

| Tab | What you can do |
| --- | --- |
| [Instrument](docs/guide.md#instrument-settings) | Read and change locks, display, current direction, sampling, microphone, vibration and logging settings with confirmation and readback. |
| [Device logs](docs/guide.md#standalone-recording) | Control standalone recording, download originals and convert binary logs to CSV. Erasing requires a verified ZIP backup. |
| Events | Inspect and export the latest 2,000 events. Starting the viewer consumes the shared device queue. |
| Device | Check firmware, storage and uptime, or synchronize the clock with the PC. |
| SCPI console | Send individual queries such as `*IDN?` and `FETCh?`. Some queries consume events or clear status registers. |
| [Advanced](docs/advanced.md) | Capture audio to WAV over direct BLE, export diagnostics, review calibration and manage firmware packages. |

> **Before changing the meter**
>
> Check current polarity with a known load. Zeroing changes the offset and cannot fix reversed polarity. Audio recording requires consent and local REC ARM. Calibration and firmware installation change the device. Read the [safeguards and recovery guidance](docs/advanced.md) first.

## Troubleshooting

- **No Bluetooth results?** Check Bluetooth permissions and disconnect any phone or gateway using the meter.
- **Missing readings?** Gaps indicate unavailable samples. Check the sensor and select **Sensors → Retry unavailable**. Independent sensors can keep running during an electrical fault.
- **Lost connection?** Direct Bluetooth [reconnects automatically](docs/guide.md#bluetooth-recovery) to the same address and identity. The SCPI console shows timestamped failures. TCP and USB require a manual reconnect. After an interrupted write, read back the device state before repeating the action.
- **Export refused?** Choose an unused filename on a local filesystem. Backup publication must be flushed successfully before erasure.

The Linux bundle and offscreen desktop workflows have been tested locally. The Windows CI job tests both simulators. Physical hardware, macOS packaging, calibration and OTA installation still need verification. See [development and packaging](docs/development.md) for tests, build commands and protocol references.

## License

T3 Open Companion is licensed under the [GNU Affero General Public License, version 3 or later](LICENSE) (`AGPL-3.0-or-later`). Third-party components retain their own licenses. In Linux and Windows packages, look for `THIRD-PARTY-NOTICES/INDEX.txt` beside the application executable. Linux packages place it under `lib/t3-companion/` in the installation prefix.
