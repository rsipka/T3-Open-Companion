# Using T3 Open Companion

[Setup](../README.md) · [Sensors](#sensors-and-session-measurements) · [Settings](#instrument-settings) · [Recording](#standalone-recording) · [Graphs](#explore-a-trace)

## Connect and measure

**USB** — firmware v0.6.1 requires BLE or a TCP gateway for live data. The optional `--usb-scpi` mode is for a compatible serial bridge or future CDC firmware. See [USB setup and firmware findings](usb.md).

- **Bluetooth LE** — Companion scans automatically on normal startup and when you select Bluetooth LE. Choose the meter by its address or platform identifier, then click **Connect**. Click **Scan** to refresh. Switching modes immediately discards the old results. An active BLE scan finishes in the background before the next scan starts. Simulator launches skip scanning. The scan lists `T3_MTR`, `XT_MTR`, `B50_MTR` and Nordic UART candidates. The app checks `*IDN?` for an ATORCH T3, XT369P or B50 with serial and firmware version before polling. Linux needs BlueZ and access to system D-Bus. On macOS grant Bluetooth permission to the terminal or app. Check that the meter's access list permits this computer and that a gateway or phone isn't occupying the connection.
- **TCP gateway** — enter a trusted Pi hostname or IP and port (default 5026). The upstream service accepts one client. Use a trusted network since this is a plaintext socket. The gateway may independently sync the clock and forward events. For a strict query-only check use direct Bluetooth.
- **Live** — set **Graphs** to 1–9 and choose each channel independently. Three or more graphs use two columns. Scroll for additional rows. Reducing the count hides the last plots and retains their channel choices for this session. Choose from 31 numeric channels. The original nine use one electrical snapshot. Additional sensor channels request only the required queries, sharing each vector reply across plots. Poll delay ranges from 100 ms to 5 seconds and excludes transmission time. Voltage, signed current, power, energy and temperature come directly from the meter. Resistance is the absolute voltage/current ratio, unavailable below 1 mA in magnitude. The app preserves the sign reported by the meter and never zeros current automatically. Firmware sign conventions, self-draw, offsets and physical current direction still need bench verification.
- **Record CSV** — choose a new local filename. Each row has a host UTC timestamp, V, A, W, Ah, Wh, D+ and D− in volts, °C and derived Ω, followed by optional sensor fields. Rows flush immediately. Stop recording before opening the file in another tool. Manual disconnect closes the file. Bluetooth recovery keeps it open.
- **Device logs** — list the device's `/log` directory and save an original file under a new filename. Choose **Convert measurements to CSV** for `meas.bin` or `meas.old` to validate each 24-byte record and CRC before saving. Invalid sensor fields stay blank. Current retains its sign. Firmware stores power as unsigned and clamps negative power to zero. A synced timestamp is Unix milliseconds, otherwise it is uptime in milliseconds. The firmware limits its catalog to one line and may omit entries. The corresponding writer must be inactive, including for rotated files. The app checks logger status and catalog size before, between and after two reads, validates the exact EOF position and compares every byte on the reverse pass. This can take twice as long. Firmware v0.6.1 has no snapshot handle or file generation ID, so leave the logger inactive throughout the transfer. The app never stops it for you. Disconnect to cancel without publishing a partial file. The firmware may flush pending measurements internally during reads.
- **Device** — read identity, build, source, Bluetooth state, uptime, UTC offset, flash usage and event counts. **Sync UTC from PC** requires confirmation and checks the synchronization flag and clock readback within two seconds of PC time. Check the computer clock first.
- **Events** — starting the viewer requires confirmation because it consumes the shared firmware event queue with `SYST:LOG:POP?`. A gateway may retrieve events first. Stopping allows an in-flight read to finish. Export the latest 2,000 rows before reconnecting. Flash event files are separate.
- **Instrument** — choose a group, click **Read group from meter**, compare **Last read** with **New value**, then click **Apply** and confirm the exact command. Apply reads the live value before deciding whether a write is needed. It checks the current vibration range or opposite sound boundary when relevant. The app repeats those checks after confirmation and verifies the setting after writing. Refreshing **Last read** preserves pending edits. Sampling changes affect the instrument and can affect the measurements it records. The meter may reject a high rate combined with long conversions or heavy averaging. Read settings again after a rejected change. A timeout after sending leaves the result unknown. Reconnect and read it again before retrying.
- **Advanced** — [Audio capture and WAV export, calibration, read-only diagnostics and firmware management](advanced.md). Use the simulator first. Calibration changes measurements and installing firmware can permanently disable the meter.
- **SCPI console** — one printable ASCII query at a time, e.g. `*IDN?`, `FETCh?`, `SYST:INFO:BUILD?` or `MMEM:CAT? "/log"`. The console excludes setters and batches. Some firmware queries have side effects such as popping events or clearing registers. Review the reference first.

An empty or invalid electrical snapshot (for example, an NTC or INA226 fault) leaves the nine electrical fields blank. Independent sensor polling and CSV recording continue. After three consecutive invalid `FETCh?` replies, the app waits at least 2, 4, 8, 16 and 30 seconds between successive attempts. A valid reply restores normal polling. After eight consecutive failures it pauses electrical queries to protect the firmware error queue. Choose **Sensors → Retry unavailable** at any time to reset the backoff and retry on the next cycle, or reconnect. A lost link, broken stream or transaction timeout (normally 5 seconds, 120 seconds for OTA verification) closes the failed connection. TCP and USB require a manual reconnect.

## Bluetooth recovery

**Auto-reconnect** is on by default for direct Bluetooth. Clear it to end the session on a lost connection. Each connection uses a fresh scan for the selected address or platform identifier. After an interruption, Companion waits 1, 2, 4, 8, 16 and then 30 seconds between attempts. Retries continue at that interval until a measurement cycle completes or you choose **Cancel retries**.

Companion checks the entire `*IDN?` response, including the serial number and firmware version, before resuming measurements. It never switches to a nearby meter based on the name. If the identity differs, recovery stops. If the address changes, cancel retries, scan and select the meter yourself.

The plots retain their history and show a gap. An open PC CSV gets one timestamped row with blank readings and `DISCONNECTED` in `current_polarity`. Measurements then continue in the same file. **Stop CSV** closes it even while waiting. Cancelling recovery, an identity mismatch or exiting the app also closes it.

The **SCPI console** shows local timestamps, errors, retries and successful connections. Only polling resumes. Pending operations and dialogs are cancelled. Settings, downloads, the event viewer, audio capture, calibration and firmware operations never restart automatically. Check the device state before repeating an interrupted write. A deliberate disconnect or firmware installation reboot requires a manual connection.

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

### XT369P and B50 readings

The firmware handles voltage scaling, signed current and accelerometer orientation. Companion applies no additional correction. Only the two USB data fields of an XT369P or B50 snapshot may contain the unavailable value `9.91E37`. Companion leaves `dp_volts` and `dm_volts` empty in exports and switches any selected D+ or D− graph to voltage or current. Reconnecting a T3 makes both choices available again. The simulator uses the board’s factory deadband. Connecting never writes that value to the meter.

### B50 controls and raw traces

On the B50, hold **Brightness (BR)** alone for two seconds to toggle key lock. Hold **Function (FN)** alone for three seconds to release remote lockout. Holding both keys together can start the bootloader. AUTO uses normal current polarity on this model. Check the sign and scaling with a known load. The B50 lacks a haptic motor but still has a vibration sensor.

**Instrument → Appearance** reads the meter’s theme catalogue, including BLACK. Brightness is available in 10% steps when the firmware advertises `DISP:BRIG?` and its setter. Dimming can introduce 10 and 20 kHz tones in microphone readings. The B50 branch has no font selector. Set the screen-off timer locally in **Settings → Display**.

**Device → Raw trace** appears when the meter advertises both trace queries. Choose a zero-based start index and read up to 12 voltage and signed current pairs. Export CSV saves the displayed values in mV and mA without another query. The count, capacity, sample rate and span come from a separate status query before the read. The live circular buffer can shift even within one reply. Index 0 is the oldest entry at read time. Avoid stitching windows together or treating indices as timestamps. The trace has no polarity flags.

### Current polarity

Companion reads `SYST:HELP:HEADers?` once when connecting. When the firmware advertises `SENS:CURR:REV:BOARD?`, Companion checks the board and direction status immediately before and after each `FETCh?`. The sample timestamp remains the receipt time of `FETCh?`. The firmware reports status separately, so a change that reverses between checks can go undetected. Avoid changing direction settings while measuring. The signed value always comes from the meter.

Live CSV and graph CSV append `current_polarity`. A warning above the tabs remains visible while polarity is uncertain, even when other operations update the status line.

| Value | Meaning |
| --- | --- |
| `OK` | Firmware reports a resolved direction. This does not independently verify wiring. |
| `FALLBACK` | The meter assumed normal direction after detection failed. Check the sign before using this reading. |
| `PENDING` | Detection is in progress. The firmware withholds signed readings. |
| `UNCERTAIN` | The two board or direction reports differed. Do not rely on the sign of this sample. |
| `UNKNOWN` | Status was unavailable, malformed or unsupported, including on v0.6.1. |
| `DIRECTION_REQUEST_NORMAL`, `DIRECTION_REQUEST_REVERSED`, `DIRECTION_REQUEST_AUTO` | Companion paused sampling to request this direction mode. The graph breaks here and the CSV row has blank measurements. The marker records the request even if verification fails. |
| `PAUSED` | An audio capture interrupted PC sampling. The row contains no measurements. |

Converted device logs retain the raw flags and append `current_polarity`. Flag bit 3 marks `FALLBACK`. Other records are `UNKNOWN` because older firmware did not store this flag and a log can predate a firmware update.

## Instrument settings

Each group reads only its own settings. Missing or invalid responses leave the affected editor disabled. The simulator accepts the same settings for UI testing and does not model sensor physics or every firmware constraint.

| Group | Controls |
| --- | --- |
| Meter | Home layout, rotation, averaging, sample rate, bus and shunt conversion times in µs (sent together), current deadband in mA |
| Locks | Screen lock and remote lockout, with the last reported lock reasons |
| Appearance | Colour themes from the meter, brightness, smooth or pixel font where supported, and V/A/W letters on the home screen |
| Current direction | AUTO (board detection), NORMAL (manual) or REVERSED (manual) |
| Vibration | Monitor on/off, full scale in g, RMS threshold in mg |
| Microphone | Monitor on/off, gain, ADC rate, DC blocker, FFT size and window |
| Sound zones | Low and high boundaries in relative dB, hysteresis, dwell time |
| Device logger | Interval 100–60,000 ms, file limit 16,384–655,360 bytes, CIRC or STOP mode and event mirroring to flash |

**Firmware support.** Select a group and click **Read group from meter**. Companion checks advertised commands at connection time. Firmware v0.6.1 supports remote lockout. Screen lock is available on the T3 and XT369P hold-bar development branches. [Firmware PR #7](https://github.com/ksstech/ate-atorch-t3-open/pull/7) adds appearance controls. BIG has no separate command header, so Companion offers it under **Meter → Home layout** when the meter advertises the home unit letters query. A custom build with only that query might reject BIG. Companion verifies the layout after writing.

**Unlocking the meter.** Screen lock (`LOCAL`) survives Bluetooth disconnect. Hold the left button (BR on B50) alone for two seconds to toggle it, or turn off **Screen lock** in Companion. Remote lockout (`REMOTE`) clears on BLE disconnect or a three-second screen hold (hold FN for three seconds on B50). Busy operations can also lock the meter. Read the group again after local changes. Turning off one lock leaves other reasons intact.

**Changing direction.** PC recording can continue during a change. Only changes requested through Companion’s Instrument tab produce markers. Stop standalone device logging first if you need a single sign convention. Verify the sign with a known load afterward. Selecting either manual mode disables AUTO even if the sign stays the same. Re-select AUTO to return to board detection. Applying these settings does not store calibration or change previous samples.

**Diagnostics.** On supporting firmware, **Device → Read device info** includes heap statistics since boot and task stack usage in bytes. Each task reports peak used, free, total size and a saturation flag.

Deadband changes which low currents the meter reports as zero. Changing vibration range clears its FIFO and may lower its threshold, so the app rereads the threshold. Turning on the microphone activates the meter’s acoustic monitor. Recording requires a separate action under Advanced and local REC ARM.

### Standalone recording

On **Device logs**, read status or choose **Configure** to review the logger settings. Start and stop require confirmation and verify the resulting state. Standalone recording continues after disconnect and is independent of PC CSV recording. CIRC rotates the current measurement file and can replace `meas.old`. STOP stops when full. Event mirroring is independent of measurement logging.

**Erase logs** permanently removes all four device log files, including rotated copies. Stop the logger and turn off event mirroring first. Choose a new ZIP filename. Companion downloads the originals, checks each file twice and verifies the saved ZIP by reading it back. Before enabling erasure, Companion flushes the ZIP contents and commits the new filename with a directory sync on POSIX or a write-through move on Windows. On macOS it also requests a full device flush. A failed or unsupported flush cancels erasure, even if a ZIP is visible. Use persistent local storage that honors flush requests. Review the list and type `ERASE` to proceed. Cancelling leaves the backup intact. After confirmation Companion repeats the downloads, compares every byte with the confirmed recordings and verifies the ZIP again. Keep the backup in place. Allow time for four passes over the device files.

Companion blocks settings changes during this workflow and locks its SCPI session from the final logger check through erase and readback. **Firmware v0.6.1 has no atomic conditional erase.** Leave the meter controls and other clients idle throughout. The firmware rejects active measurement logging but permits erasure during event mirroring. Changes after the last check of a file or logger flag can still be lost without a backup.

## Explore a trace

- **Window** follows the latest 10 seconds through one hour, or all retained data. The in-memory buffer holds 14,400 snapshots, so high polling speeds may retain less than one hour. Reconnecting clears the buffer. Record CSV for longer sessions.
- **Freeze** holds all traces while the cards and CSV continue updating. Wheel zoom and drag to pan also freeze the view. The horizontal axis is shared, with independent vertical axes. **Fit** restores the selected window and vertical scales. **Resume** returns to the latest data.
- Hover over any graph to inspect the nearest visible reply on each trace. Each marker and timestamp follows its own channel. Horizontal ticks are elapsed seconds. Min, mean and max cover valid samples in the visible time interval. Invalid electrical snapshots break the electrical traces while independent sensors keep their own times. Missing resistance breaks just that trace. Graph CSV exports filter each field by its receipt time. A row’s elapsed timestamp may precede the visible window when a later sensor reply falls inside it. Only in-window readings and offsets are included. **Include zero** changes the vertical scales only. Toggle grid lines or hide the cards for more room.
- **Export** saves all selected plots, including offscreen rows, as one PNG or all measured fields in the visible time interval as CSV with elapsed seconds. The snapshot is taken when you select the export action, before choosing a new filename. This is separate from ongoing UTC recording.

Completed log downloads and graph exports use a temporary file on the destination volume, then publish it without replacing an existing name. On Linux and macOS this needs hard-link support. If the volume lacks it, save to a local filesystem that supports hard links. Continuous CSV recording instead opens a new file exclusively and flushes each row.
