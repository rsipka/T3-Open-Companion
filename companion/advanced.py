"""Advanced operations are isolated from the live measurement controls."""

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from . import calibration as cal
from . import capture
from . import firmware as fw
from .device_ui import plain
from .storage import publish


class Advanced:
    def __init__(self, w):
        self.w = w
        self.busy = False
        self.cancel = asyncio.Event()
        self.image = None
        self.index = w.tabs.count()
        outer = w.page("Advanced")
        self.tabs = W.QTabWidget()
        outer.addWidget(self.tabs)
        self.buttons = []
        self.offline = []
        self.reports = {}
        self.editors = {}
        self.audio = self.panel(
            "Audio",
            "Direct BLE only • Enable the microphone in Instrument and switch on REC ARM on the meter. Record only with consent. The simulator produces silence.",
        )
        self.mode = W.QComboBox()
        self.mode.addItems(["ONESHOT", "STREAM"])
        self.codec = W.QComboBox()
        self.codec.addItems(["ADPCM", "PCM16"])
        self.duration = W.QSpinBox()
        self.duration.setRange(500, 15000)
        self.duration.setValue(1000)
        self.duration.setSuffix(" ms")
        self.mode.currentIndexChanged.connect(
            lambda index: self.duration.setEnabled(index == 0)
        )
        form = W.QFormLayout()
        for title, widget in zip(
            ("Capture", "Codec", "Duration"), (self.mode, self.codec, self.duration)
        ):
            form.addRow(title, widget)
        self.audio.addLayout(form)
        self.audio_info = plain(
            "Read status to check the sample rate and remaining arm time."
        )
        self.audio.addWidget(self.audio_info)
        line = self.row(self.audio)
        self.audio_read = self.add(line, "Read status", self.audio_status)
        self.record = self.add(line, "Record WAV…", self.record_audio)
        self.audio.addStretch()

        panel = self.panel(
            "Calibration",
            "Current zero requires an unloaded meter at the intended voltage. It changes the offset and does not correct reversed polarity. Only Store writes calibration to flash.",
        )
        line = self.row(panel)
        self.cal_read = self.add(line, "Read calibration", self.report, cal.REPORT)
        self.add(line, "Export JSON…", self.export, cal.REPORT)
        self.cal_table = self.table(panel)
        self.action = W.QComboBox()
        self.action.addItems(list(cal.ACTIONS))
        line = self.row(panel)
        line.addWidget(self.action)
        self.execute = self.add(line, "Review change…", self.calibrate)
        self.stack = W.QStackedWidget()
        self.stack.addWidget(
            plain("Read the instrument first. Review each change before applying it.")
        )
        for key, params in cal.PARAMS.items():
            box = W.QWidget()
            grid = W.QGridLayout(box)
            self.editors[key] = []
            for i, (name, lo, hi, digits) in enumerate(params):
                control = W.QDoubleSpinBox()
                control.setDecimals(digits)
                control.setRange(lo, hi)
                control.setValue(cal.DEFAULTS[key][i])
                grid.addWidget(W.QLabel(name), 2 * (i // 3), i % 3)
                grid.addWidget(control, 2 * (i // 3) + 1, i % 3)
                self.editors[key].append(control)
            self.stack.addWidget(box)
        self.stack.setMaximumHeight(145)
        panel.addWidget(self.stack)
        self.action.currentTextChanged.connect(
            lambda name: self.stack.setCurrentIndex(
                {cal.IMU: 1, cal.RIPPLE: 2}.get(cal.ACTIONS[name], 0)
            )
        )

        panel = self.panel(
            "Diagnostics",
            "Read-only snapshot • No diagnostic unlock, stress tests, register writes or queue clearing. Reports include instrument identity.",
        )
        line = self.row(panel)
        self.diagnostic = self.add(
            line, "Run diagnostics", self.report, cal.DIAGNOSTICS
        )
        self.add(line, "Export JSON…", self.export, cal.DIAGNOSTICS)
        self.diag_table = self.table(panel)

        panel = self.panel(
            "Firmware",
            "Use only a trusted AC707N T3O1 package. Verify the SHA-256 with the publisher. Keep stable power and a recovery backup. Staging stops peripherals. Installation rewrites flash and reboots the meter. XT369P and B50 recovery is unverified.",
        )
        line = self.row(panel)
        self.check = self.add(line, "Read status", self.ota_status)
        self.choose = self.add(
            line, "Inspect package…", self.open_package, offline=True
        )
        self.package = plain("No package selected")
        panel.addWidget(self.package)
        self.ota_info = plain(
            "Use OTA ARM on the meter. Diagnostic unlock must be off. Logs are never cleared to make space."
        )
        panel.addWidget(self.ota_info)
        self.conservative = W.QCheckBox("Conservative upload")
        self.conservative.setToolTip(
            "Confirm each 162-byte chunk and use 20-byte direct Bluetooth writes. Use this for unreliable links."
        )
        panel.addWidget(self.conservative)
        line = self.row(panel)
        self.stage = self.add(line, "Stage…", self.upload)
        self.verify = self.add(line, "Verify stage", self.verify_stage)
        self.discard = self.add(line, "Discard stage…", self.abort)
        self.install = self.add(line, "Install and reboot…", self.commit)
        self.install.setStyleSheet("color:#ff9c95")
        panel.addStretch()
        self.progress = W.QProgressBar()
        outer.addWidget(self.progress)
        self.progress.hide()
        line = self.row(outer)
        self.result = plain("Operations start only when requested.")
        line.addWidget(self.result, 1)
        self.stop = W.QPushButton("Stop")
        self.stop.clicked.connect(self.cancel.set)
        line.addWidget(self.stop)
        self.stop.hide()

    def panel(self, name, note):
        widget = W.QWidget()
        self.tabs.addTab(widget, name)
        layout = W.QVBoxLayout(widget)
        layout.setSpacing(12)
        layout.addWidget(plain(note))
        return layout

    def row(self, panel):
        row = W.QHBoxLayout()
        panel.addLayout(row)
        return row

    def add(self, row, title, func, *args, offline=False):
        button = W.QPushButton(title)
        row.addWidget(button)
        button.clicked.connect(lambda: self.w.run(self.run, func, *args))
        self.buttons.append(button)
        if offline:
            self.offline.append(button)
        return button

    def table(self, panel):
        table = W.QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Reading", "Last response"])
        table.verticalHeader().hide()
        table.setColumnWidth(0, 185)
        table.horizontalHeader().setSectionResizeMode(1, W.QHeaderView.Stretch)
        table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        panel.addWidget(table, 1)
        return table

    def controls(self, online):
        for button in self.buttons:
            button.setEnabled(online or button in self.offline)
        self.reports.clear()
        for table in (self.cal_table, self.diag_table):
            table.setRowCount(0)
        self.audio_info.setText("Read capture status before recording.")
        self.ota_info.setText(
            "Read OTA status before staging. Enable local OTA ARM on the meter."
        )
        self.result.setText(
            "Ready"
            if online
            else "Disconnected • Local package inspection is available."
        )

    async def run(self, func, *args):
        w = self.w
        if (
            self.busy
            or w.tools.busy
            or w.tools.watching
            or w.write_lock.locked()
            or (w.meter and not w.refresh.isEnabled())
        ):
            raise ValueError(
                "Finish the previous operation and stop the event viewer first."
            )
        async with w.write_lock:
            self.busy = True
            self.cancel.clear()
            self.result.setText("Working…")
            self.tabs.setEnabled(False)
            for i in range(self.index):
                w.tabs.setTabEnabled(i, False)
            try:
                self.query = w.meter.query if w.meter else None
                if func in (self.upload, self.commit, self.abort, self.verify_stage):
                    if w.recording:
                        raise ValueError(
                            "Stop CSV recording before firmware operations."
                        )
                    if await self.query("*IDN?") != w.status.text():
                        raise ValueError(
                            "Device identity changed. Reconnect before firmware operations."
                        )
                message = await func(*args)
                self.result.setText(message or "Cancelled")
            except Exception as exc:
                self.result.setText(
                    str(exc) or "Operation failed. Recheck device status."
                )
                raise
            finally:
                self.busy = False
                self.tabs.setEnabled(True)
                self.stop.hide()
                self.progress.hide()
                for i in range(self.index):
                    w.tabs.setTabEnabled(i, True)

    async def typed(self, title, text, word):
        box = W.QInputDialog(self.w)
        box.setWindowTitle(title)
        box.setLabelText(
            self.w.status.text() + "\n\n" + text + "\n\nType " + word + " to confirm."
        )
        for label in box.findChildren(W.QLabel):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
        box.setMinimumWidth(470)
        return await self.w.dialog(box) and box.textValue() == word

    async def audio_status(self):
        state, mode, codec, rate, arm, secs, size, samples, drops, ms = (
            await self.query(capture.STATUS)
        ).split(",")
        self.audio_info.setText(
            f"{state}  ·  {mode}  ·  {codec}  ·  {rate} Hz  ·  REC ARM {'on' if arm == '1' else 'off'} ({secs} s)\n{samples} samples  ·  {size} bytes  ·  {drops} drops  ·  {ms} ms transfer"
        )
        return "Capture status updated"

    async def record_audio(self):
        if not hasattr(self.w.meter.session.link, "client"):
            raise ValueError("Use direct BLE or Simulator for WAV capture.")
        mode, codec, ms = (
            self.mode.currentText(),
            self.codec.currentText(),
            self.duration.value(),
        )
        rate = await capture.ready(self.query)
        capture.check_size(rate, codec, ms, mode)
        path = await self.w.destination(f"{self.w.board_name}-audio.wav")
        duration = f"{ms} ms" if mode == "ONESHOT" else "until Stop or 300 seconds"
        if not path or not await self.w.tools.confirm(
            "Record microphone",
            f"Live measurements and PC CSV sampling pause during audio. Leave the device logger off. Set {mode}, {codec} and record {rate} Hz for {duration} to {path}? Capture settings stay on the meter. Confirm everyone present has consented.",
        ):
            return
        self.stop.show()
        data = await capture.record(
            self.w.meter,
            rate,
            codec,
            ms,
            mode,
            self.cancel,
            self.result.setText,
            on_pause=self.w.audio_gap,
        )
        self.w.message.setText("Measurement polling resumed")
        publish(path, data)
        return f"Saved WAV to {path}"

    async def report(self, commands):
        table = self.cal_table if commands is cal.REPORT else self.diag_table
        table.setRowCount(0)
        self.reports.pop(id(commands), None)
        rows = {}
        for name, cmd in commands.items():
            value = await self.query(cmd)
            rows[name] = value
            row = table.rowCount()
            table.insertRow(row)
            for col, text in enumerate((name, value or "Unavailable")):
                table.setItem(row, col, W.QTableWidgetItem(text))
            if cmd[:-1] in self.editors and value:
                key = cmd[:-1]
                for widget, v in zip(
                    self.editors[key],
                    cal.coefficients(key, map(float, value.split(","))).split(","),
                    strict=True,
                ):
                    widget.setValue(float(v))
        table.resizeRowsToContents()
        self.reports[id(commands)] = {
            "device": self.w.status.text(),
            "utc": datetime.now(UTC).isoformat(),
            "readings": rows,
        }
        return f"Received {sum(bool(v) for v in rows.values())} of {len(commands)} readings"

    async def export(self, commands):
        data = self.reports.get(id(commands))
        if not data:
            raise ValueError("Read a snapshot first.")
        path = await self.w.destination(
            f"{self.w.board_name}-"
            + ("calibration" if commands is cal.REPORT else "diagnostics")
            + ".json"
        )
        if path:
            publish(path, json.dumps(data, indent=2).encode())
            return f"Saved {path}"

    async def calibrate(self):
        cmd = cal.ACTIONS[self.action.currentText()]
        before = await cal.snapshot(self.query, cmd)
        values = [x.value() for x in self.editors.get(cmd, [])]
        if values:
            previous = (
                self.reports.get(id(cal.REPORT), {})
                .get("readings", {})
                .get("Accelerometer" if cmd == cal.IMU else "Ripple")
            )
            if (
                not previous
                or cal.coefficients(cmd, map(float, previous.split(","))) != before
            ):
                raise ValueError(
                    "Read the latest calibration before editing coefficients."
                )
        target = cmd + (" " + cal.coefficients(cmd, values) if values else "")
        warning = {
            cal.CURRENT: "Disconnect the load and keep the supply steady. This replaces the current offset and cannot fix polarity.",
            "CAL:STOR": "Overwrite saved calibration with active IMU, ripple and trim values in flash.",
            "CAL:LOAD": "Replace active coefficients with saved values.",
        }.get(cmd, "This changes live readings on the instrument.")
        if not await self.typed(
            self.action.currentText(),
            f"{warning}\nCurrent state {before}\nCommand {target}",
            "ZERO" if cmd == cal.CURRENT else "APPLY",
        ):
            return
        result = await cal.apply(self.query, cmd, before, values)
        await self.report(cal.REPORT)
        return result

    def update_target(self):
        board = self.w.meter.board if self.w.meter else None
        mismatch = board and self.image and self.image.model != board.name
        reason = (
            f"{self.image.model} firmware cannot be used on {board.name}."
            if mismatch
            else ""
        )
        for button in (self.stage, self.verify, self.install):
            button.setEnabled(bool(board and self.image and not mismatch))
            button.setToolTip(reason)
        if mismatch:
            self.result.setText(reason)
        return reason

    async def open_package(self):
        dialog = W.QFileDialog(self.w, "Inspect T3O1 package")
        dialog.setOption(W.QFileDialog.DontUseNativeDialog)
        dialog.setFileMode(W.QFileDialog.ExistingFile)
        if await self.w.dialog(dialog):
            path = Path(dialog.selectedFiles()[0])
            self.image = None
            self.update_target()
            self.package.setText("No valid package selected")
            self.image = await asyncio.to_thread(fw.load, path)
            self.package.setText(
                f"{self.image.model}  ·  {path.name}  ·  {len(self.image.raw):,} bytes  ·  app {self.image.length:,} bytes\nSHA-256  {self.image.digest}"
            )
            return (
                self.update_target()
                or "Package integrity checked. Publisher authenticity requires independent verification."
            )

    async def ota_status(self):
        state, armed, n, total, crc, verified = fw.numbers(
            await self.query(fw.STATUS), 6
        )
        last = await self.query("DIAG:OTA:LAST?")
        self.ota_info.setText(
            f"{ {0: 'Idle', 1: 'Staging', 2: 'Verified', 3: 'Committing'}.get(state, 'Error') }  ·  armed {armed}  ·  {n:,} / {total:,} bytes  ·  CRC32 {crc:08X}  ·  verified {verified}\nLast update  {last}"
        )
        return "Firmware status updated"

    def selected(self):
        if not self.image:
            raise ValueError("Inspect the trusted T3O1 package first.")
        fw.check_model(self.w.status.text(), self.image)
        return self.image

    async def upload(self):
        image = self.selected()
        if not await self.w.tools.confirm(
            "Stage firmware",
            f"Stage {len(image.raw):,} bytes of {image.model} firmware? This stops peripherals. Installation is separate and logs are preserved.\nSHA-256 {image.digest}",
        ):
            return
        self.stop.show()
        self.progress.setRange(0, len(image.raw))
        self.progress.setValue(0)
        self.progress.show()
        meter = self.w.meter
        async with meter.acquisition:
            if await self.query("*IDN?") != self.w.status.text():
                raise ValueError("Connected instrument changed. Staging cancelled.")
            self.w.measurement_gap("PAUSED")
            self.w.sensors.show_readings({}, [])
            started = time.monotonic()

            def confirmed(done, total):
                self.progress.setValue(done)
                elapsed = time.monotonic() - started
                speed = done / max(elapsed, 0.001)
                minutes, seconds = divmod(round((total - done) / speed), 60)
                self.result.setText(
                    f"{done:,} / {total:,} bytes confirmed  •  {speed:,.0f} B/s  •  about {minutes}:{seconds:02} left"
                )

            await fw.stage(
                self.query,
                image,
                confirmed,
                self.cancel,
                conservative=self.conservative.isChecked(),
            )
            await self.ota_status()
        return "Upload complete. Verify stage before installation."

    async def verify_stage(self):
        await fw.verify(self.query, self.selected())
        await self.ota_status()
        return "Device verified the selected package. Installation is separate."

    async def abort(self):
        previous = await self.query(fw.STATUS)
        if fw.numbers(previous, 6)[0] not in (1, 2, 4):
            raise ValueError("No disposable stage.")
        if not await self.w.tools.confirm(
            "Discard firmware stage", "Remove the staged package and disarm OTA?"
        ):
            return
        if await self.query(fw.STATUS) != previous:
            raise ValueError("Stage changed. Review it again.")
        if fw.numbers(await self.query(fw.STATUS, write="SYST:OTA:ABOR"), 6)[0] != 0:
            raise ValueError("Discard unconfirmed.")
        return await self.ota_status()

    async def commit(self):
        image = self.selected()
        if fw.numbers(await self.query(fw.STATUS), 6) != (2, 1, *image.identity, 1):
            raise ValueError(
                "Verify the selected stage and enable local OTA ARM first."
            )
        if not await self.w.tools.confirm(
            "Install firmware and reboot",
            f"Install {image.model} firmware and reboot now? This permanently rewrites flash. A bad image or power loss can brick the meter. Check power, your recovery backup and the publisher’s digest.\nSHA-256 {image.digest}",
        ):
            return
        meter = self.w.meter
        self.w.connect_button.setEnabled(False)
        try:
            if await self.query("*IDN?") != self.w.status.text():
                raise ValueError(
                    "Connected instrument changed. Installation cancelled."
                )
            await fw.install(meter.session, image)
        finally:
            if meter.session.closed:
                await self.w.disconnect()
            else:
                self.w.connect_button.setEnabled(True)
        return "Install command sent. Reconnect after reboot to check the build and last OTA status. Do not retry blindly."
