# Advanced tools in Companion

The four panels target [T3 open firmware v0.6.1](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/command-reference.md). Try them with `python -m companion --demo` first. The simulator uses in-memory settings and files, silent audio, and simulated arming. Its installation ends the session without writing firmware. No physical meter, microphone or Bluetooth radio is needed.

Stop the event viewer and finish pending transfers before running an advanced operation. Avoid changing the meter locally or through other clients while a change is pending. A link failure after a write can leave the result unknown. Reconnect and inspect the actual state before deciding what to do next.

## Audio

**Stop device measurement logging before audio capture.** The meter suspends flash writes during capture. Its 32-record buffer can fill in 3.2 seconds at a 100 ms interval. Companion checks the logger before setup and again before starting. If logging is active, it blocks capture and leaves logging untouched. Use **Device** to stop logging deliberately. Keep it off until capture finishes. The firmware cannot check the logger and start capture atomically.

1. Connect over **direct BLE**. The meter sends audio packets on the dedicated 6E400005 notify characteristic. The SCPI TCP socket and experimental USB serial link do not carry these packets.
2. In **Instrument → Microphone**, read the settings, enable the monitor and select a rate. On the meter use **CFG_AUD → REC ARM**. Arming expires and is cleared by disconnect. Check **Advanced → Audio → Read status**. Only record with consent.
3. Choose ONESHOT for 500–15,000 ms of ADPCM or PCM16 within 53,248 bytes. For example, 1 second of 16 kHz PCM16 fits. STREAM uses ADPCM at 8–24 kHz. The meter needs an ATT MTU of at least 241 and sufficient free memory.
4. Choose **Record WAV**, select a new filename and confirm. Capture settings remain on the device. Stop ends a stream or cancels an unfinished single shot. Streams end automatically after at most 300 seconds. Monitor settings stay enabled until you turn them off.

After confirmation, Companion finishes any in-flight measurement cycle and pauses polling through audio transfer and cleanup. SCPI traffic can delay BLE audio packets. A gap in all graphs and a blank measurement row marked `PAUSED` in an open PC CSV identify the interruption. Polling resumes automatically after success, cancellation or failure if the meter remains connected.

Companion checks packet CRC, order, session, codec, sample rate, drop flags and final sample count. It rejects the WAV if the meter reports drops or its final count differs from the decoded audio. It decodes independent IMA blocks or little-endian PCM16 to mono 16-bit WAV. The recording stays in memory until a valid trailer arrives. Missing or aborted data can prevent the entire file from being saved. If the link drops, check the meter's REC indicator. See [T3A1 framing](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/firmware/core/t3_audio_cap.h).

## Calibration

Read and export a JSON snapshot before changing anything. It includes factory OEM values, saved calibration status, active IMU and ripple coefficients, zero timestamp and sensor context. The export is a reference for manual recovery, not a flash backup. The factory values are read-only.

- **Zero current** replaces the current offset. Disconnect the load, use the intended supply voltage and confirm with `ZERO`. A changed timestamp indicates completion. Check polarity separately against a known load. Companion preserves the reported sign.
- **Zero altitude** uses current pressure as the reference. The app checks for near-zero altitude. There is no independent QNH readback. **Tare orientation** and **Clear tare** check relative mode. Screen rotation can clear the tare.
- **Set accelerometer** accepts three offsets in mg and three gains. **Set ripple** accepts gain, offset in mV and high/low pass frequencies in Hz. Follow the [firmware calibration procedure](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/scpi/calibration.md) with reference instruments. Read again after any external edits. Reset actions restore identity coefficients in RAM.
- **Store** writes the active accelerometer, ripple and trim calibration to flash. Companion checks that the saved sequence advances. **Load** replaces active values from a valid saved calibration. Review the refreshed coefficients since the firmware supplies no dedicated success acknowledgement for Load. These operations do not save the current zero, pressure or orientation reference. Review the exact command and type `APPLY` to authorize each change.

## Diagnostics

Run a read-only snapshot of the build, sampler, memory, UI, display, I²C buses, microphone, audio link, Bluetooth, storage, crash record and last update. Empty replies show as unavailable. JSON includes device identity and UTC time. Review before sharing. The panel never enables disruptive diagnostic commands or clears logs.

## Firmware

**Installation can render a meter unusable.** Use stable power, a known-good recovery backup and a trusted image for the connected board. Review the [upstream recovery guide](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/docs/INSTALL.md) first. Use a direct BLE connection for development. Gateway timeouts can interrupt long verification. This workflow has only been tested against the simulator.

Both boards use the AC707N chip and the T3O1 container. Companion looks for the open firmware identity string in the decompressed application and rejects missing or conflicting board markers, including conflicts with stock BLE names. The filename plays no role. A mismatched package disables staging, verification and installation. Companion rechecks the live identity during these actions, including immediately before commit. These checks cannot authenticate an image or identify a physical board already running the wrong firmware. XT369P recovery is unverified. Do not rely on T3 recovery instructions for XT369P.

1. Choose **Inspect package**. This works offline. Select a T3O1 AC707N package from a trusted source. The upstream [packer](https://github.com/ksstech/ate-atorch-t3-open/blob/v0.6.1/scripts/t3_ota_push.py) can prepare one offline from the correct application binary with `--pack-only --app app.bin --out update.t3ota`. Do not use a whole flash dump or slot image. Check the displayed SHA-256 independently. Checksums and decompression establish integrity, not origin or device compatibility.
2. Stop PC CSV recording, device logging, event mirroring and audio capture. Read OTA status. Leave diagnostic unlock off and enable **OTA ARM** on the meter. Staging stops peripherals including the microphone. Choose **Stage…**, review the size and digest, then click **Yes**. The app requests no log deletion, checks available space, and pauses live polling during the upload. It checks the confirmed byte count, total size, running CRC and sequence mismatch count after up to three 162-byte chunks. Direct Bluetooth uses the reported write limit up to 240 bytes. Speed and remaining time use confirmed bytes. **Stop** allows the current group to finish and may leave a partial stage. A mismatch or timeout stops the transfer without replay. Inspect the meter before starting again. For unreliable links, select **Conservative upload** before staging to confirm each chunk and use 20-byte direct Bluetooth writes. **Discard stage** requires confirmation and removes the staged file.
3. **Verify stage** requests a device-side decompression check and compares the result with the selected image. This query allows up to 120 seconds. If disconnected, reconnect and inspect status. Never assume a timeout means the operation failed. Staging and verification never trigger installation.
4. Re-arm locally if the five-minute window expired. Only after verifying, select **Install and reboot…**, check the displayed digest and click **Yes**. Both firmware prompts default to **Cancel**. Companion checks the package and armed state again, issues the command once and closes the session. Do not interrupt power. Allow the device to finish rebooting. Reconnect manually and check **Device → Read device info** and **Advanced → Firmware → Read status**. A sent command does not prove installation succeeded.
