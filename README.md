# ATORCH T3 Companion

A local desktop meter for the **ATORCH T3 with open firmware v0.6.1**. The app talks SCPI over Bluetooth LE or an existing Pi gateway. Original ATorch binary firmware is unsupported. No account, cloud service or gateway is needed for direct BLE.

## Run

Use Python 3.11 or 3.12 with a desktop session. On Linux and macOS, from this directory run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m companion --demo
```

On Windows in PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m companion --demo
```

Omit `--demo` for the connection screen. With the environment activated, `t3-companion` also launches it. The simulator produces negative current, a sample event file and temporary instrument settings. Its standalone logger simulates records during FETCH polling. Its files, event queue, clock and settings live only for that connection. It implements a subset of console queries.

## Connect and measure

**USB** — firmware v0.6.1 requires BLE or a TCP gateway for live data. The optional `--usb-scpi` mode is for a compatible serial bridge or future CDC firmware. See [USB setup and firmware findings](docs/usb.md).

- **Bluetooth LE** — enable Bluetooth, click **Scan**, select the meter by its address or platform identifier, then click **Connect**. The scan lists T3_MTR and Nordic UART candidates. The app checks `*IDN?` for `ATORCH,T3,` before polling. Linux needs BlueZ and access to system D-Bus. On macOS grant Bluetooth permission to the terminal or app. Check that the meter's access list permits this computer and that a gateway or phone isn't occupying the connection.
- **TCP gateway** — enter a trusted Pi hostname or IP and port (default 5026). The upstream service accepts one client. Use a trusted network since this is a plaintext socket. The gateway may independently sync the clock and forward events. For a strict query-only check use direct Bluetooth.
- **Live** — set **Graphs** to 1–9 and choose each channel independently. Three or more graphs use two columns. Scroll for additional rows. Reducing the count hides the last plots and retains their channel choices for this session. Choose from 31 numeric channels. The original nine use one electrical snapshot. Additional sensor channels request only the required queries, sharing each vector reply across plots. Poll delay ranges from 100 ms to 5 seconds and excludes transmission time. Voltage, signed current, power, energy and temperature come directly from the meter. Resistance is the absolute voltage/current ratio, unavailable below 1 mA in magnitude. The app never zeros current automatically or reverses its sign. Firmware sign conventions, self-draw, offsets and physical current direction still need bench verification.
- **Record CSV** — choose a new local filename. Each row has a host UTC timestamp, V, A, W, Ah, Wh, D+ and D− in volts, °C and derived Ω, followed by optional sensor fields. Rows flush immediately. Stop recording before opening the file in another tool. Disconnect also closes the file.
- **Device logs** — list the device's `/log` directory and save an original file under a new filename. Choose **Convert measurements to CSV** for `meas.bin` or `meas.old` to validate each 24-byte record and CRC before saving. Invalid sensor fields stay blank. Current retains its sign. Firmware stores power as unsigned and clamps negative power to zero. A synced timestamp is Unix milliseconds, otherwise it is uptime in milliseconds. The firmware limits its catalog to one line and may omit entries. The corresponding writer must be inactive, including for rotated files. The app checks logger status and catalog size before, between and after two reads, validates the exact EOF position and compares every byte on the reverse pass. This can take twice as long. Firmware v0.6.1 has no snapshot handle or file generation ID, so leave the logger inactive throughout the transfer. The app never stops it for you. Disconnect to cancel without publishing a partial file. The firmware may flush pending measurements internally during reads.
- **Device** — read identity, build, source, Bluetooth state, uptime, UTC offset, flash usage and event counts. **Sync UTC from PC** requires confirmation and checks the synchronization flag and clock readback within two seconds of PC time. Check the computer clock first.
- **Events** — starting the viewer requires confirmation because it consumes the shared firmware event queue with `SYST:LOG:POP?`. A gateway may retrieve events first. Stopping allows an in-flight read to finish. Export the latest 2,000 rows before reconnecting. Flash event files are separate.
- **Instrument** — choose a group, click **Read group from T3**, compare **Last read** with **New value**, then click **Apply** and confirm the exact command. Apply reads the live value before deciding whether a write is needed. It checks the current vibration range or opposite sound boundary when relevant. The app repeats those checks after confirmation and verifies the setting after writing. Refreshing **Last read** preserves pending edits. Sampling changes affect the instrument and can affect the measurements it records. The meter may reject a high rate combined with long conversions or heavy averaging. Read settings again after a rejected change. A timeout after sending leaves the result unknown. Reconnect and read it again before retrying.
- **Advanced** — [Audio capture and WAV export, calibration, read-only diagnostics and firmware management](docs/advanced.md). Use the simulator first. Calibration changes measurements and installing firmware can permanently disable the meter.
- **SCPI console** — one printable ASCII query at a time, e.g. `*IDN?`, `FETCh?`, `SYST:INFO:BUILD?` or `MMEM:CAT? "/log"`. The console excludes setters and batches. Some firmware queries have side effects such as popping events or clearing registers. Review the reference first.

An empty or invalid electrical snapshot (for example, an NTC or INA226 fault) leaves the nine electrical fields blank. Independent sensor polling and CSV recording continue. After three consecutive invalid `FETCh?` replies, the app waits at least 2, 4, 8, 16 and 30 seconds between successive attempts. A valid reply restores normal polling. After eight consecutive failures it pauses electrical queries to protect the firmware error queue. Choose **Sensors → Retry unavailable** at any time to reset the backoff and retry on the next cycle, or reconnect. A lost link, broken stream or transaction timeout (normally 5 seconds, 120 seconds for OTA verification) ends the session. After a disconnect, click **Connect** again or rescan. Reconnection is manual. No commands are replayed.

## Sensors and session measurements

Select checkboxes in **Sensors** to monitor groups together. Switch between their tabs to inspect them. Selecting a sensor in a **Live** graph independently requests its measurements even if its group is unchecked. Change the graph back to an electrical channel and uncheck the group to stop those queries. Graph freeze only affects the time plots.

| Group | Readings and interpretation |
| --- | --- |
| Ripple | Peak-to-peak voltage and frequency from separate captures. The firmware amplitude scale needs scope verification. Weak signals can return 0 Hz and high frequencies may alias. |
| Environment | Pressure in hPa and altitude in m relative to the device’s pressure reference. Requires a barometer. |
| Motion | Signed X, Y, Z and magnitude in mg, pitch, roll, tilt, orientation state and absolute or relative reference. Undefined roll near vertical is blank. |
| Vibration | RMS and peak for the most recent 100 ms window. |
| Audio | Relative level in dBrel, sound zone, dominant frequency and 32 spectrum bars from 0 to half the microphone sample rate. The bars are firmware scores from 0 to 100. No waveform is recorded. |
| Session | Voltage extrema, maximum absolute current, peak power, load and session durations, peak and last current-zero times, configured and realized sampler rates, period, longest loop and yields. Device timestamps show UTC when synchronized and uptime otherwise. Cleared timestamps show a dash. |

For a walkthrough launch with `--demo`, check **Motion** and **Session**, then select **Pitch** and **Accel X** on Live. To try the spectrum, go to **Instrument → Microphone**, read the group, set the monitor to On and confirm **Apply**. Check **Audio** in Sensors. The vibration monitor works the same way. On real hardware these changes activate the respective sensors. Selecting a graph or checking a group never enables them.

Extra queries run serially each cycle, including during electrical backoff. The PC records the receipt time of each response. These times include transport latency and do not establish when the hardware sampled a signal. Enabling many groups slows updates. Missing sensor replies leave gaps without discarding valid electrical data. After three invalid replies for an optional query, use **Retry unavailable** to resume it. A transport timeout still disconnects the session.

Both CSV formats keep their original first ten columns and append the same optional columns, including `band_01` through `band_32` in ascending frequency order. Each optional field has a corresponding `*_offset_s` column. Add the offset in seconds to the row’s `utc` or `elapsed_s` value (receipt of the electrical reply, or cycle start when the electrical query was skipped) to obtain the sensor reply time. For example, a pressure offset of 0.125 means the pressure reply arrived 125 ms later. All fields in a vector reply share one offset. Unselected or unavailable measurements are blank. A failed query that returned an invalid reply can still have an offset. For device timestamps, each `*_ms` value has a corresponding `*_synced` flag indicating Unix time (1) or uptime (0).

## Instrument settings

Each group reads only its own settings. Missing or invalid responses leave the affected editor disabled. The simulator accepts the same settings for UI testing and does not model sensor physics or every firmware constraint.

| Group | Controls |
| --- | --- |
| Meter | Home layout, rotation, averaging, sample rate, bus and shunt conversion times in µs (sent together), current deadband in mA |
| Vibration | Monitor on/off, full scale in g, RMS threshold in mg |
| Microphone | Monitor on/off, gain, ADC rate, DC blocker, FFT size and window |
| Sound zones | Low and high boundaries in relative dB, hysteresis, dwell time |
| Device logger | Interval 100–60,000 ms, file limit 16,384–655,360 bytes, CIRC or STOP mode and event mirroring to flash |

Deadband changes which low currents the meter reports as zero. Changing vibration range clears its FIFO and may lower its threshold, so the app rereads the threshold. Turning on the microphone activates the meter’s acoustic monitor. Recording requires a separate action under Advanced and local REC ARM.

### Standalone recording

On **Device logs**, read status or choose **Configure** to review the logger settings. Start and stop require confirmation and verify the resulting state. Standalone recording continues after disconnect and is independent of PC CSV recording. CIRC rotates the current measurement file and can replace `meas.old`. STOP stops when full. Event mirroring is independent of measurement logging.

**Erase logs** permanently removes all four device log files, including rotated copies. Stop the logger and turn off event mirroring first. Choose a new ZIP filename. Companion downloads the originals, checks each file twice and verifies the saved ZIP by reading it back. Before enabling erasure, Companion flushes the ZIP contents and commits the new filename with a directory sync on POSIX or a write-through move on Windows. On macOS it also requests a full device flush. A failed or unsupported flush cancels erasure, even if a ZIP is visible. Use persistent local storage that honors flush requests. Review the list and type `ERASE` to proceed. Cancelling leaves the backup intact. After confirmation Companion repeats the downloads, compares every byte with the confirmed recordings and verifies the ZIP again. Keep the backup in place. Allow time for four passes over the device files.

Companion blocks settings changes during this workflow and locks its SCPI session from the final logger check through erase and readback. **Firmware v0.6.1 has no atomic conditional erase.** Leave the T3 controls and other clients idle throughout. The firmware rejects active measurement logging but permits erasure during event mirroring. Changes after the last check of a file or logger flag can still be lost without a backup.

## Explore a trace

- **Window** follows the latest 10 seconds through one hour, or all retained data. The in-memory buffer holds 14,400 snapshots, so high polling speeds may retain less than one hour. Reconnecting clears the buffer. Record CSV for longer sessions.
- **Freeze** holds all traces while the cards and CSV continue updating. Wheel zoom and drag to pan also freeze the view. The horizontal axis is shared, with independent vertical axes. **Fit** restores the selected window and vertical scales. **Resume** returns to the latest data.
- Hover over any graph to inspect the nearest visible reply on each trace. Each marker and timestamp follows its own channel. Horizontal ticks are elapsed seconds. Min, mean and max cover valid samples in the visible time interval. Invalid electrical snapshots break the electrical traces while independent sensors keep their own times. Missing resistance breaks just that trace. Graph CSV exports filter each field by its receipt time. A row’s elapsed timestamp may precede the visible window when a later sensor reply falls inside it. Only in-window readings and offsets are included. **Include zero** changes the vertical scales only. Toggle grid lines or hide the cards for more room.
- **Export** saves all selected plots, including offscreen rows, as one PNG or all measured fields in the visible time interval as CSV with elapsed seconds. The snapshot is taken when you select the export action, before choosing a new filename. This is separate from ongoing UTC recording.

Completed log downloads and graph exports use a temporary file on the destination volume, then publish it without replacing an existing name. On Linux and macOS this needs hard-link support. If the volume lacks it, save to a local filesystem that supports hard links. Continuous CSV recording instead opens a new file exclusively and flushes each row.

## Development

From an activated environment run

```sh
python -m pip install -e ".[dev]"
python -m pytest -q
ruff check companion tests
ruff format --check companion tests
```

Tests use a local TCP listener, mocked Bleak and the offscreen Qt application. No physical meter is required. The UI test drives the module entry point, including save dialogs, display readback and reconnect.

`companion/transport.py` provides a serialized SCPI session over any async link with open, send, close and a line reader. NUS uses 20-byte writes without response to RX and reassembles TX notifications through LF. TCP and experimental USB serial use the same framing. Replies can span many chunks, up to 64 KiB of ASCII payload per line excluding LF or CRLF. Longer replies close the session to prevent stale data from reaching a later query. A timeout retires the stream to prevent late replies from being assigned to later commands. `t3.py` owns instrument-specific parsing and commands. Add a profile with its own identification, sample schema and operations, then select that profile and adapt the dashboard metrics in `ui.py`. The current UI intentionally expects a T3.

Protocol checked against [command reference](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/command-reference.md), [Pi guide](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/pi-gateway.md), [SCPI handlers](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/proto/t3_scpi.c), [filesystem](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/core/t3_fs.c) and [gateway source](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/gateway/pi/t3-ble-gateway.py) at commit `9f1f123797fb877258899a6f37b75e35372ca757`. The optional sensor queries and parsers are in `companion/measurements.py`. The client uses `FETCh?`, `MMEM:CAT?` and `MMEM:DATA:HEX?` (up to 96 bytes per read).

## Native bundles

Build separately on each target OS and architecture in an activated project environment. Use a fresh output directory or move an earlier build aside.

```sh
python -m pip install -e ".[package]"
pyinstaller --clean --windowed --onedir --name T3-Companion --collect-submodules bleak companion/__main__.py
```

Keep the entire output folder together. On Linux launch `dist/T3-Companion/T3-Companion --demo`. On Windows run `dist\T3-Companion\T3-Companion.exe --demo`. On macOS add `info_plist={"NSBluetoothAlwaysUsageDescription": "Connect to your ATORCH T3 meter."}` to the generated spec's BUNDLE arguments, rebuild with `pyinstaller T3-Companion.spec`, and test the .app. Before distribution review bundled dependency licenses, sign the builds and notarize on macOS. Verify permissions, discovery, disconnect and file saving on each target. Only Linux has been exercised locally.
