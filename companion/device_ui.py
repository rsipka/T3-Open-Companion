"""Device actions are explicit and use the same serialized session as polling."""

import asyncio
import csv
import io
from collections import deque

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from . import management as api
from .measurements import timestamp
from .storage import publish


def plain(text):
    label = W.QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


class DeviceTools:
    def __init__(self, window, logs):
        self.window = window
        self.online_buttons = []
        self.events = deque(maxlen=2000)
        self.watching = False
        self.busy = False
        self.log_status = plain("Read status to inspect the meter’s standalone logger.")
        logs.addWidget(self.log_status)
        self.actions = W.QWidget()
        line = W.QHBoxLayout(self.actions)
        line.setContentsMargins(0, 0, 0, 0)
        self.refresh = self.button(line, "Read status", self.refresh_logger)
        self.start = self.button(line, "Start…", self.change_logger, True)
        self.stop = self.button(line, "Stop…", self.change_logger, False)
        self.button(line, "Configure", self.configure)
        line.addStretch()
        self.erase = self.button(line, "Erase logs…", self.erase_logs)
        self.erase.setStyleSheet("color:#ff9c95")
        logs.addWidget(self.actions)

        events = window.page("Events")
        line = W.QHBoxLayout()
        events.addLayout(line)
        self.watch = W.QPushButton("Start viewer…")
        self.watch.clicked.connect(self.toggle_events)
        line.addWidget(self.watch)
        self.online_buttons.append(self.watch)
        self.counts = plain("Viewer stopped")
        line.addWidget(self.counts)
        line.addStretch()
        self.export = W.QPushButton("Export CSV…")
        self.export.clicked.connect(lambda: window.run(self.export_events))
        self.export.setEnabled(False)
        line.addWidget(self.export)
        self.table = W.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Device time", "Severity", "Source", "Event", "Value 1", "Value 2"]
        )
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.setColumnWidth(0, 255)
        self.table.horizontalHeader().setSectionResizeMode(3, W.QHeaderView.Stretch)
        events.addWidget(self.table, 1)
        events.addWidget(
            plain(
                "Viewing consumes the shared event queue. Flash logs are separate. The latest 2,000 rows stay here until the next connection."
            )
        )

        device = window.page("Device")
        line = W.QHBoxLayout()
        device.addLayout(line)
        self.info = self.button(line, "Read device info", self.refresh_device)
        self.sync = self.button(line, "Sync UTC from PC…", self.sync_clock)
        line.addStretch()
        self.trace_panel = W.QWidget()
        trace_line = W.QHBoxLayout(self.trace_panel)
        trace_line.setContentsMargins(0, 0, 0, 0)
        trace_line.addWidget(plain("Raw trace · start index (0 = oldest)"))
        self.trace_start = W.QSpinBox()
        self.trace_start.setRange(0, 4999)
        trace_line.addWidget(self.trace_start)
        self.trace_button = self.button(
            trace_line, "Read up to 12 samples…", self.read_trace
        )
        trace_line.addStretch()
        device.addWidget(self.trace_panel)
        self.details = W.QFormLayout()
        self.details.setVerticalSpacing(12)
        device.addLayout(self.details)
        device.addStretch()
        device.addWidget(
            plain(
                "Values reflect the last read. Clock offset includes link latency. A Pi gateway may also synchronize the clock."
            )
        )

    def button(self, line, text, func, *args):
        widget = W.QPushButton(text)
        widget.clicked.connect(lambda: self.window.run(self.action, func, *args))
        line.addWidget(widget)
        self.online_buttons.append(widget)
        return widget

    async def action(self, func, *args):
        if self.busy:
            return
        self.busy = True
        self.actions.setEnabled(False)
        self.trace_panel.setEnabled(False)
        self.info.setEnabled(False)
        self.sync.setEnabled(False)
        try:
            await func(*args)
        finally:
            self.busy = False
            self.actions.setEnabled(True)
            self.trace_panel.setEnabled(True)
            self.info.setEnabled(True)
            self.sync.setEnabled(True)

    def controls(self, online):
        self.trace_panel.hide()
        self.trace_start.setValue(0)
        for widget in self.online_buttons:
            widget.setEnabled(online)
        self.watching = False
        self.watch.setText("Start viewer…")
        self.log_status.setText("Read status to inspect the meter’s standalone logger.")
        self.reset_info()

    def connected(self):
        self.events.clear()
        self.table.setRowCount(0)
        self.export.setEnabled(False)
        self.counts.setText("Viewer stopped")

    def reset_info(self):
        while self.details.rowCount():
            self.details.removeRow(0)
        self.details.addRow(
            plain("Read device info to see firmware, connection, clock and storage.")
        )

    async def confirm(self, title, description):
        box = W.QMessageBox(
            W.QMessageBox.Question,
            title,
            "",
            W.QMessageBox.Yes | W.QMessageBox.Cancel,
            self.window,
        )
        box.setTextFormat(Qt.PlainText)
        box.setText(self.window.status.text() + "\n\n" + description)
        box.setDefaultButton(W.QMessageBox.Cancel)
        return await self.window.dialog(box) == W.QMessageBox.Yes

    async def read_trace(self):
        start = self.trace_start.value()
        meter = self.window.meter
        count, capacity, rate, span, rows = await meter.trace_window(start)
        box = W.QDialog(self.window)
        box.setWindowTitle(f"{meter.board.name} · Raw voltage and current")
        layout = W.QVBoxLayout(box)
        layout.addWidget(
            plain(
                f"Before read · {count:,} / {capacity:,} samples · {rate} Hz · {span:,} ms"
            )
        )
        table = W.QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels(
            ["Buffer index", "Voltage (mV)", "Current (mA)"]
        )
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        for i, row in enumerate(rows):
            for col, value in enumerate(row):
                table.setItem(i, col, W.QTableWidgetItem(str(value)))
        layout.addWidget(table)
        layout.addWidget(
            plain(
                "The buffer rotates while being read. Indices are relative to the oldest sample. Timing and polarity status are unavailable."
            )
        )
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Close)
        buttons.addButton("Export CSV…", W.QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(box.accept)
        buttons.rejected.connect(box.reject)
        layout.addWidget(buttons)
        box.resize(520, 540)
        if await self.window.dialog(box):
            path = await self.window.destination(f"{meter.board.name}-trace.csv")
            if path:
                output = io.StringIO(newline="")
                writer = csv.writer(output)
                writer.writerow(("buffer_index", "voltage_mV", "current_mA"))
                writer.writerows(rows)
                publish(path, output.getvalue().encode("ascii"))
                self.window.message.setText(f"Saved {len(rows)} raw samples to {path}")

    async def refresh_device(self):
        self.reset_info()
        meter = self.window.meter
        info = await api.device_info(meter.query)
        info.update(await meter.diagnostics())
        self.details.removeRow(0)
        for key, value in info.items():
            label = plain(value)
            label.setStyleSheet("color:#6ae2cb")
            self.details.addRow(key, label)

    async def sync_clock(self):
        if not await self.confirm(
            "Set device clock",
            "Set the meter’s UTC clock to this computer’s current time? This affects future log timestamps.",
        ):
            return
        self.reset_info()
        ms = await api.sync_clock(self.window.meter.query)
        self.window.message.setText("Verified device time • " + timestamp(ms, 1))
        await self.refresh_device()

    def show_logger(self, status):
        self.log_status.setText(
            f"Last read   •   {'Recording' if status.active else 'Stopped'}   ·   {status.interval:,} ms   ·   {status.mode}   ·   {status.records:,} records   ·   {status.size:,} bytes   ·   {status.drops:,} dropped   ·   Events {'on' if status.events else 'off'}"
        )

    async def refresh_logger(self):
        state = await api.logger_status(self.window.meter.query)
        self.show_logger(state)
        return state

    async def configure(self):
        self.window.group.setCurrentText("Device logger")
        self.window.tabs.setCurrentWidget(self.window.group.parentWidget())

    async def change_logger(self, active):
        state = await self.refresh_logger()
        if state.active == active:
            self.window.message.setText("The device logger is already in that state.")
            return
        if active:
            prompt = f"Start flash logging every {state.interval} ms in {state.mode} mode? It continues after disconnect. CIRC can overwrite meas.old."
        else:
            prompt = "Stop measurement logging and flush pending records to flash?"
        if not await self.confirm("Device logger", prompt):
            return
        self.log_status.setText("Verifying logger state…")
        try:
            self.show_logger(
                await api.set_logging(self.window.meter.query, active, state)
            )
        except Exception:
            self.log_status.setText(
                "Logger state unknown. Read status before retrying."
            )
            raise
        self.window.message.setText("Verified device logger state.")
        await self.window.list_files()

    async def erase_logs(self):
        if self.window.write_lock.locked():
            raise ValueError("Wait for the setting change to finish.")
        async with self.window.write_lock:
            self.window.pages.setEnabled(False)
            try:
                await self.backup_and_erase()
            finally:
                self.window.pages.setEnabled(True)

    def transfer_progress(self, done, total):
        self.window.progress.setRange(0, max(1, total))
        self.window.progress.setValue(done)

    async def backup_and_erase(self):
        meter = self.window.meter
        await api.inventory(meter)
        path = await self.window.destination(f"{self.window.board_name}-backup.zip")
        if not path:
            return
        self.window.message.setText("Saving and verifying all device logs…")
        backup = await api.backup_logs(meter, path, self.transfer_progress)
        self.window.message.setText(f"Verified backup saved to {path}")
        box = W.QInputDialog(self.window)
        box.setWindowTitle("Erase device logs")
        box.setLabelText(
            "Permanently erase meas.bin, meas.old, events.csv and events.old on this meter?\n"
            + self.window.status.text()
            + "\n"
            + "\n".join(f"{k}  ·  {len(v):,} bytes" for k, v in backup.files.items())
            + f"\nVerified backup saved to {path}\n"
            + "\nFirmware cannot erase conditionally. Do not change the meter or use another client. "
            + "New events written after the final check can be lost without a backup."
            + "\n\nType ERASE to confirm. This cannot be undone."
        )
        for label in box.findChildren(W.QLabel):
            label.setTextFormat(Qt.PlainText)
        box.setOkButtonText("Erase device logs")
        if not await self.window.dialog(box) or box.textValue() != "ERASE":
            return
        self.window.files.clear()
        self.window.save.setEnabled(False)
        self.window.message.setText(
            "Checking device logs against the backup before erasing…"
        )
        self.show_logger(await api.clear_logs(meter, backup, self.transfer_progress))
        self.window.message.setText("Verified removal of saved meter logs.")
        await self.window.list_files()

    def toggle_events(self):
        if self.watching:
            self.watching = False
            self.watch.setEnabled(False)
        else:
            self.watch.setEnabled(False)
            self.window.run(self.view_events)

    async def view_events(self):
        try:
            if not await self.confirm(
                "Read live events",
                "Start consuming events with SYST:LOG:POP? Each event is removed from the shared queue and may no longer reach another viewer or gateway. An in-flight read can finish after Stop.",
            ):
                return
            self.watching = True
            self.watch.setText("Stop viewer")
            self.watch.setEnabled(True)
            query = self.window.meter.query
            while self.watching:
                queued, drops = api.event_counts(await query("SYST:LOG:COUN?"))
                self.counts.setText(
                    f"Last count   ·   {queued} queued   ·   {drops} dropped"
                )
                for _ in range(min(queued, 8)):
                    if not self.watching:
                        break
                    event = api.parse_event(await query("SYST:LOG:POP?"))
                    if event is None:
                        break
                    self.add_event(event)
                await asyncio.sleep(0.1 if queued > 8 else 0.5)
        finally:
            self.watching = False
            self.counts.setText(f"Viewer stopped   ·   {len(self.events)} retained")
            self.watch.setText("Start viewer…")
            self.watch.setEnabled(True)

    def add_event(self, event):
        self.events.append(event)
        if self.table.rowCount() == self.events.maxlen:
            self.table.removeRow(0)
        row = self.table.rowCount()
        self.table.insertRow(row)
        ms, synced, *details = event
        for col, value in enumerate(
            [timestamp(ms, synced) if ms or synced else "0.000 s uptime", *details]
        ):
            self.table.setItem(row, col, W.QTableWidgetItem(str(value)))
        self.table.scrollToBottom()
        self.export.setEnabled(True)

    async def export_events(self):
        events = list(self.events)
        path = await self.window.destination(f"{self.window.board_name}-events.csv")
        if path:
            output = io.StringIO(newline="")
            writer = csv.writer(output)
            writer.writerow(
                ("ts_ms", "synced", "severity", "source", "tag", "v1", "v2")
            )
            writer.writerows(events)
            publish(path, output.getvalue().encode("utf8"))
            self.window.message.setText(f"Saved {len(events)} events to {path}")
