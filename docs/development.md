# Development and packaging

[Install the desktop app](../README.md#quick-start) first. Use the same virtual environment for the following commands.

## Tests

The package metadata, About dialog, window title and CLI all read the application version from `companion/__init__.py`. Update the separate firmware target only after checking protocol compatibility.

From an activated environment run

```sh
python -m pip install -e ".[dev]"
python -m pytest -q
ruff check companion tests
ruff format --check companion tests
```

Tests use a local TCP listener, mocked Bleak and the offscreen Qt application. No physical meter is required. The UI test drives the module entry point, including save dialogs, display readback and switching between T3 and XT369P. For manual checks use `--demo` and `--demo-xt369p`.

`companion/transport.py` provides a serialized SCPI session over any async link with open, send, close and a line reader. NUS uses 20-byte writes without response to RX and reassembles TX notifications through LF. TCP and experimental USB serial use the same framing. Replies can span many chunks, up to 64 KiB of ASCII payload per line excluding LF or CRLF. Longer replies close the session to prevent stale data from reaching a later query. A timeout retires the stream to prevent late replies from being assigned to later commands. `t3.py` owns instrument-specific parsing and commands. Add a profile with its own identification, sample schema and operations, then select that profile and adapt the dashboard metrics in `ui.py`. The current UI intentionally expects a T3.

Protocol checked against [command reference](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/command-reference.md), [Pi guide](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/pi-gateway.md), [SCPI handlers](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/proto/t3_scpi.c), [filesystem](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/core/t3_fs.c) and [gateway source](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/gateway/pi/t3-ble-gateway.py) at commit `9f1f123797fb877258899a6f37b75e35372ca757`. The optional sensor queries and parsers are in `companion/measurements.py`. The client uses `FETCh?`, `MMEM:CAT?` and `MMEM:DATA:HEX?` (up to 96 bytes per read).

## Native bundles

Build separately on each target OS and architecture in an activated project environment. Use a fresh output directory or move an earlier build aside.

```sh
python -m pip install -e ".[package]"
pyinstaller --clean --windowed --onedir --name T3-Companion --collect-submodules bleak companion/__main__.py
```

Keep the entire output folder together. On Linux launch `dist/T3-Companion/T3-Companion --demo`. On Windows run `dist\T3-Companion\T3-Companion.exe --demo`. On macOS add `info_plist={"NSBluetoothAlwaysUsageDescription": "Connect to your ATORCH meter."}` to the generated spec's BUNDLE arguments, rebuild with `pyinstaller T3-Companion.spec`, and test the .app. Before distribution review bundled dependency licenses, sign the builds and notarize on macOS. Verify permissions, discovery, disconnect and file saving on each target. Only Linux has been exercised locally.
