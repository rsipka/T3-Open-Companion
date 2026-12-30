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

`companion/transport.py` provides a serialized SCPI session over any async link with open, send, close and a line reader. NUS uses 20-byte writes without response to RX and reassembles TX notifications through LF. TCP and experimental USB serial use the same framing. Replies can span many chunks, up to 64 KiB of ASCII payload per line excluding LF or CRLF. Longer replies close the session to prevent stale data from reaching a later query. A timeout retires the stream to prevent late replies from being assigned to later commands. `t3.py` owns instrument-specific parsing and commands. Add a profile with its own identification, sample schema and operations, then select that profile and adapt the dashboard metrics in `ui.py`. The supported board identities and capabilities live in `companion/models.py`.

Protocol checked against [command reference](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/command-reference.md), [Pi guide](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/pi-gateway.md), [SCPI handlers](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/proto/t3_scpi.c), [filesystem](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/core/t3_fs.c) and [gateway source](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/gateway/pi/t3-ble-gateway.py) at commit `9f1f123797fb877258899a6f37b75e35372ca757`. The optional sensor queries and parsers are in `companion/measurements.py`. The client uses `FETCh?`, `MMEM:CAT?` and `MMEM:DATA:HEX?` (up to 96 bytes per read).

## Native bundles

Build separately on each target OS and architecture in an activated project environment. Use a fresh output directory or move an earlier build aside.

```sh
python -m pip install -e ".[package]"
pyinstaller --clean --windowed --onedir --name T3-Companion --collect-submodules bleak companion/__main__.py
```

Keep the entire output folder together. On Linux launch `dist/T3-Companion/T3-Companion --demo`. On Windows run `dist\T3-Companion\T3-Companion.exe --demo`. On macOS add `info_plist={"NSBluetoothAlwaysUsageDescription": "Connect to your ATORCH meter."}` to the generated spec's BUNDLE arguments, rebuild with `pyinstaller T3-Companion.spec`, and test the .app. Before distribution review bundled dependency licenses, sign the builds and notarize on macOS. Verify permissions, discovery, disconnect and file saving on each target. Only Linux has been exercised locally.

## Desktop packages and releases

The [Desktop packages workflow](../.github/workflows/packages.yml) runs tests and native x64 and ARM64 builds on Windows and Linux for pull requests, pushes to `main`, manual dispatch and pushed `v*` tags. CI artifacts expire after 14 days.

On Windows x64 or ARM64 with native Python 3.12 and the project environment activated, run `python -m pip install -e ".[dev,package]"` and `python packaging/windows.py`. The script freezes the GUI and extracts the portable ZIP from `dist/windows/` to a temporary directory to test both simulators. After both tests pass, it writes the ZIP checksum to `dist/windows/SHA256SUMS.windows-<arch>`. Check a download with `Get-FileHash .\t3-companion-*-windows-*.zip -Algorithm SHA256`.

To publish, review the licenses and successful build results, then push a tag matching `v` plus the exact version in `companion/__init__.py`. Only a tag push can run the release job with repository write access. All four native jobs must succeed. The job checks the tag still points to the built commit, verifies that each build manifest matches exactly its own architecture’s packages, and creates a GitHub Release with generated notes, eight Linux packages, two Windows ZIPs and a combined `SHA256SUMS`. These unsigned release downloads persist independently of CI artifacts. Existing releases are never overwritten.

### Third-party notices

Use the packaging scripts for redistribution. The bare PyInstaller command above produces a development build. The scripts use PyInstaller's PYZ and COLLECT records to match frozen files to installed wheel metadata, including transitive dependencies. On Linux, they also resolve system libraries with `dpkg-query` and include the corresponding package copyright files. Keep the build records and the same virtual environment through the smoke tests. Every extracted package must match the generated notices byte for byte.

Review `THIRD-PARTY-NOTICES/INDEX.txt`, the per-wheel native file lists and the [supplemental notice sources](../packaging/notices/README.md) before tagging. Packaging uses Qt 6.12 to match the attribution set. Refresh those texts when changing Qt series. Check the Windows runtime DLL inventory and redistribution terms on the Windows runner. The checks verify notice inclusion. Source availability, relinking requirements and the terms for redistributing runtime binaries still need release review.

## Linux packages

### Reproduce locally

Use Ubuntu 24.04 on x86-64 or ARM64, or Mint 22 on x86-64. Build on the target architecture. The ARM target requires a 64-bit OS and uses `aarch64` for AppImage, RPM and Flatpak, and `arm64` for DEB. Install the system packages listed in the workflow's **Install build tools** step. The build downloads a pinned AppImage runtime on first use and verifies its SHA-256. Run from the repository root with the project virtual environment activated.

```sh
python -m pip install -e '.[dev,package]'
python -m pip check
python -m pytest -q
packaging/linux/freeze.sh
packaging/linux/package.sh
packaging/linux/check.sh
```

The generated files are under `dist/linux/<version>/<arch>/`. Build scripts replace files for the current version and update the checksum list. The standalone development bundle in `dist/T3-Companion/` stays separate. Use a clean build machine for distributable binaries. A newer host may introduce newer system library requirements.

The checks extract AppImage, DEB and RPM, and install Flatpak into a disposable user repository. Each launcher must report the expected version and show a signed XT369P simulator reading before exiting. No meter is needed. With `org.freedesktop.Platform//25.08` installed **system-wide**, run `packaging/linux/check.sh --sandbox` to also launch the T3 simulator through Flatpak. CI uses the default checks. Native package installation, real Bluetooth and display integration need separate testing.

### Try an artifact

Unzip the Actions artifact, change into its directory and run `sha256sum -c SHA256SUMS.linux-*` for a CI artifact or `sha256sum -c SHA256SUMS` for a local build. These are unsigned test builds. Verify that you trust the source before installation. Checksums only detect corruption. Review project and bundled dependency licenses before publishing releases.

| Format | Target and usage |
| --- | --- |
| AppImage | Linux x86-64 or ARM64, built on glibc 2.39. After ZIP extraction run `chmod +x *.AppImage`, then launch the file. If FUSE is unavailable, pass `--appimage-extract-and-run`. |
| DEB | Ubuntu 24.04 or compatible. Install with `sudo apt install ./t3-companion_*.deb`. |
| RPM | Fedora-compatible system with glibc 2.39 or newer. Install with `sudo dnf install ./t3-companion-*.rpm`. |
| Flatpak | Run `flatpak install --user --bundle ./t3-companion-*.flatpak`, then `flatpak run io.github.rsipka.T3Companion`. The bundle references Flathub for the Freedesktop 25.08 runtime. |

The DEB and RPM install `t3-companion` and a desktop entry. The Flatpak allows network access for TCP, BlueZ over system D-Bus for BLE, and Documents and Downloads for file dialogs. The sandbox grants no general USB serial access. Use a native build for experimental serial bridges.
