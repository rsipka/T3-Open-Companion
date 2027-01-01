import asyncio
import csv
import io
import sys
import time
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path

import qasync
from PySide6 import QtWidgets as W
from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer

from . import APP_NAME, __version__, theme
from .advanced import Advanced
from .demo import Demo
from .device_ui import DeviceTools
from .editors import editor
from .graphs import METRICS, Graphs
from .management import recording_csv
from .models import B50, BOARDS, T3_BOARD
from .sensors import Sensors
from .settings import DIRECTION, GROUPS, NOTES, REMOTE, SCREEN, SETTINGS, SWITCH, THEME
from .storage import publish
from .t3 import CSV_FIELDS, ELECTRICAL, T3, IdentityChanged, Sample
from .transport import Nordic, Session, Tcp, discover, rediscover
from .usb import UsbSerial, candidates

RETRY_DELAYS = (1, 2, 4, 8, 16, 30)


def row(parent, *items):
    layout = W.QHBoxLayout()
    parent.addLayout(layout)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)


def combo(items):
    widget = W.QComboBox()
    widget.addItems(items)
    return widget


def button(text, action):
    widget = W.QPushButton(text)
    widget.clicked.connect(lambda: action())
    return widget


class Window(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}  ·  v{__version__}")
        self.setWindowIcon(theme.mark())
        self.resize(1160, 790)
        self.jobs = set()
        self.scan_task = None
        self.scan_jobs = set()
        self.discovery_lock = asyncio.Lock()
        self.recovery = None
        self.ble_address = None
        self.meter = None
        self.board_name = "T3"
        self.recording = None
        self.closing = False
        self.disconnecting = False
        self.done = asyncio.Event()

        root = W.QWidget()
        self.setCentralWidget(root)
        layout = W.QVBoxLayout(root)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(8)
        logo = W.QLabel()
        logo.setPixmap(self.windowIcon().pixmap(32, 32))
        title = W.QLabel(APP_NAME)
        title.setObjectName("title")
        self.version = button(f"v{__version__}", lambda: theme.about(self))
        self.version.setObjectName("version")
        self.version.setAccessibleName("About " + APP_NAME)
        self.version.setToolTip("About this build and firmware compatibility")
        self.status = W.QLabel("Disconnected")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName("muted")
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.badge = W.QLabel()
        self.badge.setAlignment(Qt.AlignCenter)
        self.connection_state("Offline")
        row(layout, logo, title, self.version, None, self.status, self.badge)
        layout.addSpacing(3)
        self.mode = combo(["Bluetooth LE", "TCP gateway", "Simulator"])
        if "--usb-scpi" in sys.argv:
            self.mode.addItem("USB serial (experimental)")
        self.demo_model = combo(list(BOARDS))
        self.demo_model.setAccessibleName("Simulated board")
        self.devices = W.QComboBox()
        self.devices.setMinimumWidth(320)
        self.devices.setSizeAdjustPolicy(
            W.QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.scan = button("Scan", self.start_scan)
        self.auto_reconnect = W.QCheckBox("Auto-reconnect")
        self.auto_reconnect.setChecked(True)
        self.auto_reconnect.setToolTip(
            "After a BLE interruption, find the same address and verify its identity before resuming measurements."
        )
        self.host = W.QLineEdit()
        self.host.setPlaceholderText("Pi hostname or IP")
        self.port = W.QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(5026)
        self.connect_button = button("Connect", self.toggle)
        self.connect_button.setObjectName("primary")
        self.connect_button.setMinimumWidth(140)
        row(
            layout,
            self.mode,
            self.demo_model,
            self.devices,
            self.host,
            self.port,
            self.connect_button,
            self.auto_reconnect,
            None,
            self.scan,
        )
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.mode_changed()
        self.polarity_warning = W.QLabel()
        self.polarity_warning.setStyleSheet(
            "color:#ffc67a; font-weight:600; padding:3px"
        )
        self.polarity_warning.setWordWrap(True)
        self.polarity_warning.hide()
        layout.addWidget(self.polarity_warning)
        self.tabs = W.QTabWidget()
        layout.addWidget(self.tabs)
        self.build_dashboard()
        self.sensors = Sensors()
        self.sensor_errors = {}
        self.sensors.retry.clicked.connect(self.retry_unavailable)
        self.tabs.addTab(self.sensors, "Sensors")
        self.build_logs()
        self.build_settings()
        self.build_console()
        self.advanced = Advanced(self)
        self.message = W.QLabel("Select a connection or try the simulator.")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.message.setObjectName("foot")
        self.elapsed = W.QLabel()
        self.elapsed.setObjectName("muted")
        self.elapsed.setToolTip("Elapsed time since this connection started")
        footer = W.QHBoxLayout()
        footer.addWidget(self.message, 1)
        footer.addWidget(self.elapsed)
        layout.addLayout(footer)
        self.controls(False)
        self.setStyleSheet(theme.STYLE)

    def connection_state(self, state):
        fg, bg = {
            "Live": ("#70e9c9", "#12342e"),
            "Offline": ("#b2c5d5", "#20303d"),
            "Reconnecting": ("#ffd593", "#3d3224"),
            "Connecting": ("#ffd593", "#3d3224"),
            "Simulator": ("#c3b4ff", "#2b2744"),
        }[state]
        self.badge.setStyleSheet(
            f"background:{bg};color:{fg};font-size:12px;font-weight:600;padding:5px 10px;border-radius:8px"
        )
        self.badge.setText("●  " + state)

    def page(self, name):
        widget = W.QWidget()
        self.tabs.addTab(widget, name)
        layout = W.QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(7)
        return layout

    def build_dashboard(self):
        layout = self.page("Live")
        cards = W.QWidget()
        grid = W.QHBoxLayout(cards)
        grid.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(cards)
        self.values = {}
        for key, (name, unit, color, _) in METRICS.items():
            card = W.QFrame()
            card.setObjectName("metric")
            box = W.QVBoxLayout(card)
            box.setContentsMargins(11, 9, 11, 10)
            box.setSpacing(4)
            caption = W.QLabel(name)
            caption.setObjectName("muted")
            units = W.QLabel(unit)
            units.setStyleSheet(f"color:{color};font-weight:600;font-size:13px")
            row(box, caption, None, units)
            label = W.QLabel("—")
            label.setStyleSheet(f"font-size:21px;font-weight:600;color:{color}")
            box.addWidget(label)
            self.values[key] = label
            grid.addWidget(card, 1)
        self.rate = combo(
            ["100 ms", "250 ms", "500 ms", "1000 ms", "2000 ms", "5000 ms"]
        )
        self.rate.setCurrentIndex(2)
        self.record = button("Record CSV…", self.toggle_record)
        self.record.setObjectName("record")
        hint = W.QLabel("Wheel to zoom   ·   Drag to pan   ·   Hover to inspect")
        hint.setObjectName("muted")
        self.graphs = Graphs()
        self.graphs.expand.toggled.connect(cards.setHidden)
        self.graphs.export.connect(lambda kind: self.run(self.export_graph, kind))
        layout.addWidget(self.graphs, 1)
        row(
            layout,
            hint,
            None,
            W.QLabel("Poll delay"),
            self.rate,
            self.record,
        )

    def build_logs(self):
        layout = self.page("Device logs")
        self.write_lock = asyncio.Lock()
        self.tools = DeviceTools(self, layout)
        self.convert = W.QCheckBox("Convert measurements to CSV")
        self.refresh = button("List files", lambda: self.run(self.list_files))
        self.save = button("Download original…", lambda: self.run(self.download))
        row(
            layout,
            W.QLabel("/log   •   Original device files"),
            None,
            self.refresh,
            self.convert,
            self.save,
        )
        self.files = W.QListWidget()
        layout.addWidget(self.files)
        self.files.currentItemChanged.connect(self.update_download)
        self.convert.toggled.connect(
            lambda: self.update_download(self.files.currentItem())
        )
        self.update_download(None)
        self.progress = W.QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        layout.addWidget(
            W.QLabel(
                "Only inactive logs can be saved. Each file is read twice to verify its contents."
            )
        )

    def build_settings(self):
        layout = self.page("Instrument")
        self.group = combo(list(GROUPS))
        self.read_settings = button(
            "Read group from meter", lambda: self.run(self.load_settings)
        )
        row(
            layout,
            self.group,
            self.read_settings,
            None,
            W.QLabel("Read before editing   ·   Confirm each change"),
        )
        self.pages = W.QStackedWidget()
        self.group.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.options = {}
        self.notes = {}
        self.readbacks = {}
        self.loaded = {}
        for group, settings in GROUPS.items():
            page = W.QWidget()
            self.pages.addWidget(page)
            box = W.QVBoxLayout(page)
            grid = W.QGridLayout()
            box.addLayout(grid)
            grid.setColumnStretch(0, 2)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(2, 1)
            for column, title in enumerate(["Setting", "Last read", "New value"]):
                grid.addWidget(W.QLabel(title), 0, column)
            for index, (key, spec) in enumerate(settings.items(), 1):
                select = editor(key, spec)
                select.setMinimumWidth(210)
                select.setToolTip(key)
                apply = button("Apply…", lambda k=key: self.run(self.apply_setting, k))
                self.options[key] = (select, apply)
                self.readbacks[key] = W.QLabel("—")
                self.readbacks[key].setStyleSheet("color:#6ae2cb")
                label = W.QLabel(spec.label)
                label.setToolTip(key)
                for col, widget in enumerate(
                    (label, self.readbacks[key], select, apply)
                ):
                    grid.addWidget(widget, index, col)
            if group == "Locks":
                self.lock_status = W.QLabel()
                box.addWidget(self.lock_status)
            note = W.QLabel()
            self.notes[group] = note
            note.setWordWrap(True)
            box.addWidget(note)
            box.addStretch()
        layout.addWidget(self.pages)
        self.set_board_notes(T3_BOARD)

    def set_board_notes(self, board):
        for group, label in self.notes.items():
            label.setText(
                NOTES[group].format(
                    screen=board.screen_unlock, remote=board.remote_unlock
                )
            )
        if board == B50:
            self.notes["Current direction"].setText(
                "B50 AUTO uses normal polarity regardless of the barometer. REVERSED changes the sign. Verify with a known load. This does not zero the meter or save calibration."
            )
            self.notes["Appearance"].setText(
                self.notes["Appearance"].text()
                + " Set screen-off time on the B50 under Settings → Display."
            )

    def build_console(self):
        layout = self.page("SCPI console")
        layout.addWidget(
            W.QLabel(
                "Single queries only. Some queries consume events or clear status registers."
            )
        )
        self.output = W.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(500)
        layout.addWidget(self.output)
        self.command = W.QLineEdit("*IDN?")
        self.send = button("Query", lambda: self.run(self.ask))
        self.command.returnPressed.connect(self.send.click)
        row(layout, self.command, self.send)

    def mode_changed(self):
        if self.scan_task is not None:
            # Detach the view only. Cancelling during BlueZ StartDiscovery
            # can lose the handle needed for StopDiscovery.
            self.finish_scan(self.scan_task)
        self.auto_reconnect.setVisible(self.mode.currentIndex() == 0)
        self.demo_model.setVisible(self.mode.currentIndex() == 2)
        usb = self.mode.currentIndex() == 3
        self.devices.clear()
        self.devices.setPlaceholderText(
            "Select a USB SCPI bridge" if usb else "Scan for a nearby meter"
        )
        for widget in (self.devices, self.scan):
            widget.setVisible(self.mode.currentIndex() in (0, 3))
        if hasattr(self, "message"):
            self.message.setText(
                "Requires a USB serial SCPI bridge or compatible firmware. T3 v0.6.1 HID does not provide readings."
                if usb
                else "Select a connection or try the simulator."
            )
        for widget in (self.host, self.port):
            widget.setVisible(self.mode.currentIndex() == 1)
        if hasattr(self, "message") and self.mode.currentIndex() == 0:
            self.start_scan()

    def controls(self, online):
        self.tools.controls(online)
        self.advanced.controls(online)
        self.sensor_errors.clear()
        self.sensors.retry.setEnabled(False)
        self.sensors.show_readings({}, [])
        for widget in (
            self.mode,
            self.demo_model,
            self.devices,
            self.scan,
            self.host,
            self.port,
        ):
            widget.setEnabled(not online)
        for widget in (
            self.record,
            self.refresh,
            self.read_settings,
            self.send,
            self.command,
        ):
            widget.setEnabled(online)
        self.save.setEnabled(False)
        self.files.clear()
        self.loaded.clear()
        self.lock_status.setText("Last lock reasons · —")
        for label in self.readbacks.values():
            label.setText("—")
        for select, apply in self.options.values():
            select.setCurrentIndex(-1)
            select.setEnabled(False)
            apply.setEnabled(False)
        self.connect_button.setText("Disconnect" if online else "Connect")
        self.connect_button.setProperty("online", online)
        self.connect_button.style().unpolish(self.connect_button)
        self.connect_button.style().polish(self.connect_button)
        if not online:
            self.elapsed.clear()
            self.connection_state("Offline")

    def run(self, func, *args):
        if not self.closing:
            task = asyncio.create_task(self.guarded(func, *args))
            self.jobs.add(task)
            task.add_done_callback(self.jobs.discard)

    def connection_event(self, text):
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        self.output.appendPlainText(f"[{stamp}] {text}")

    async def guarded(self, func, *args):
        try:
            await func(*args)
        except Exception as exc:  # noqa: BLE001 - handle platform-specific BLE errors at the UI boundary
            reason = str(exc) or type(exc).__name__
            self.message.setText(reason)
            if self.meter and (self.meter.session.closed or func == self.poll):
                session = self.meter.session
                lost = session.closed or isinstance(
                    exc, (ConnectionError, TimeoutError)
                )
                reason = session.failure or reason
                self.connection_event(f"Disconnected • {reason}")
                self.message.setText(reason)
                await self.disconnect(retry=lost and not session.terminal)
            elif func in (self.connect_meter, self.search):
                self.connection_event(f"Connection failed • {reason}")

    def start_scan(self):
        if (
            self.closing
            or self.scan_task
            or not self.scan.isEnabled()
            or not self.connect_button.isEnabled()
        ):
            return
        mode = self.mode.currentIndex()
        if mode not in (0, 3):
            return
        self.scan.setEnabled(False)
        self.connect_button.setEnabled(False)
        self.devices.clear()
        text = (
            "Scanning for five seconds…" if mode == 0 else "Listing USB serial ports…"
        )
        self.devices.setPlaceholderText(text)
        self.message.setText(text)
        # A session disconnect cancels self.jobs, but must not interrupt discovery.
        self.scan_task = asyncio.create_task(self.guarded(self.search, mode))
        self.scan_jobs.add(self.scan_task)
        self.scan_task.add_done_callback(self.scan_jobs.discard)
        self.scan_task.add_done_callback(self.finish_scan)

    def finish_scan(self, task):
        if task is not self.scan_task:
            return
        self.scan_task = None
        self.devices.setPlaceholderText(
            "Select a USB SCPI bridge"
            if self.mode.currentIndex() == 3
            else "Scan for a nearby meter"
        )
        self.scan.setEnabled(True)
        self.connect_button.setEnabled(True)

    async def search(self, mode):
        try:
            if mode == 0:
                async with self.discovery_lock:
                    if self.closing or asyncio.current_task() is not self.scan_task:
                        return
                    results = await discover()
            else:
                results = await asyncio.to_thread(candidates)
        except Exception:
            if asyncio.current_task() is self.scan_task:
                raise
            return
        # A previous scan may finish after a mode switch.
        if asyncio.current_task() is not self.scan_task:
            return
        for label, device in results:
            self.devices.addItem(label, device)
        if mode == 3:
            self.devices.setCurrentIndex(-1)
            self.message.setText(
                f"{self.devices.count()} USB serial port(s). Select only a known SCPI bridge. T3 v0.6.1 HID is unsupported."
            )
        elif results:
            self.devices.setCurrentIndex(0)
            self.message.setText(
                f"{self.devices.count()} candidate(s) found. Check the address before connecting."
            )
        else:
            self.message.setText(
                "No meters found. Check Bluetooth and click Scan to retry."
            )

    def toggle(self):
        self.connect_button.setEnabled(False)
        if self.recovery:
            self.recovery.cancel()
            return
        # A simultaneous radio error must not undo an explicit disconnect.
        if self.meter:
            self.ble_address = None
        self.run(self.disconnect if self.meter else self.connect_meter)

    async def connect_meter(self):
        session = None
        self.ble_address = None
        self.controls(True)
        self.tabs.setEnabled(False)
        self.status.setText("")
        self.connection_state("Connecting")
        try:
            match self.mode.currentIndex():
                case 0:
                    if not self.devices.currentData():
                        raise ValueError("Scan and select a meter first.")
                    self.ble_address = self.devices.currentData().address
                    link = await self.fresh_ble(self.ble_address)
                case 1:
                    if not self.host.text().strip():
                        raise ValueError("Enter a gateway hostname.")
                    link = Tcp(self.host.text().strip(), self.port.value())
                case 3:
                    selected = self.devices.currentData()
                    if not selected:
                        raise ValueError("Scan and select a known USB SCPI bridge.")
                    if not await self.tools.confirm(
                        "Open USB serial port",
                        f"Open {selected.device} at 115200 baud and send the *IDN? query? "
                        "Only proceed with a known ATORCH SCPI bridge or compatible firmware. "
                        "Opening a serial port can reset unrelated devices. A non-isolated USB connection can distort current readings.",
                    ):
                        return
                    link = UsbSerial(selected)
                case _:
                    link = Demo(BOARDS[self.demo_model.currentText()])
            session = Session(link)
            meter = T3(session)
            async with asyncio.timeout(20):
                await link.open()
                identity = await meter.identify()
            self.retries = 0
            self.identity = identity
            self.board_name = meter.board.name
            self.status.setText(identity)
            self.connection_state("Simulator" if isinstance(link, Demo) else "Live")
            self.connection_event(
                f"Connected • {self.ble_address or self.mode.currentText()} • {identity}"
            )
            self.polarity_warning.hide()
            self.graphs.clear()
            self.graphs.set_board(meter.board)
            self.set_board_notes(meter.board)
            self.tools.connected()
            self.start = time.monotonic()
            self.message.setText(
                "Signed current as reported by the meter  ·  No automatic zero or polarity correction"
            )
            self.meter = meter
            self.advanced.update_target()
            self.tools.trace_panel.setVisible(meter.has_trace)
            self.run(self.poll)
        finally:
            if not self.meter:
                if session:
                    await session.close()
                self.controls(False)
                self.status.setText("Disconnected")
            self.connect_button.setEnabled(True)
            self.tabs.setEnabled(True)

    async def fresh_ble(self, address):
        self.status.setText(f"Finding {address}")
        async with asyncio.timeout(10):
            device = await rediscover(address)
        self.devices.setItemData(self.devices.currentIndex(), device)
        return Nordic(device)

    async def recover_ble(self, address, identity):
        self.controls(False)
        self.measurement_gap("DISCONNECTED")
        self.connect_button.setEnabled(True)
        self.auto_reconnect.setEnabled(False)
        self.connection_state("Reconnecting")
        self.connect_button.setText("Cancel retries")
        for widget in (self.mode, self.scan, self.devices):
            widget.setEnabled(False)
        self.tabs.setEnabled(True)
        self.record.setEnabled(self.recording is not None)
        self.recovery = asyncio.current_task()
        try:
            while not self.closing:
                delay = RETRY_DELAYS[min(self.retries, len(RETRY_DELAYS) - 1)]
                self.retries += 1
                attempt = self.retries
                self.status.setText(f"Retry {attempt} in {delay} s")
                self.message.setText(
                    f"Waiting for {address} • See SCPI console for connection history"
                )
                await asyncio.sleep(delay)
                session = None
                try:
                    link = await self.fresh_ble(address)
                    session = Session(link)
                    meter = T3(session)
                    self.status.setText("Checking meter identity")
                    async with asyncio.timeout(20):
                        await link.open()
                        await meter.identify(expected=identity)
                    session.check_connection()
                except IdentityChanged as exc:
                    self.connection_event(str(exc))
                    self.message.setText(str(exc))
                    self.devices.setCurrentIndex(-1)
                    return
                except Exception as exc:  # noqa: BLE001 - platform BLE errors vary
                    reason = str(exc) or type(exc).__name__
                    self.connection_event(
                        f"Retry {attempt} • {address} • {(session and session.failure) or reason}"
                    )
                    continue
                else:
                    if self.closing:
                        return
                    self.controls(True)
                    self.status.setText(identity)
                    self.connection_state("Live")
                    self.meter = meter
                    self.advanced.update_target()
                    self.tools.trace_panel.setVisible(meter.has_trace)
                    self.connection_event(f"Reconnected • {address} • {identity}")
                    self.message.setText(
                        "Measurements resumed • Check interrupted operations before retrying"
                    )
                    self.run(self.poll)
                    return
                finally:
                    if session and not self.meter:
                        await session.close()
        except asyncio.CancelledError:
            self.connection_event("Reconnection cancelled")
            self.message.setText("Reconnection cancelled")
            raise
        finally:
            self.recovery = None
            self.auto_reconnect.setEnabled(True)

    async def disconnect(self, *, retry=False):
        meter, self.meter = self.meter, None
        if not meter:
            return
        self.disconnecting = True
        self.connect_button.setEnabled(False)
        self.tabs.setEnabled(False)
        others = self.jobs - {asyncio.current_task()}
        for job in others:
            job.cancel()
        await asyncio.gather(*others, return_exceptions=True)
        await meter.session.close()
        self.disconnecting = False
        try:
            if (
                retry
                and self.ble_address
                and self.auto_reconnect.isChecked()
                and not self.closing
            ):
                await self.recover_ble(self.ble_address, self.identity)
            elif not retry:
                self.connection_event("Session ended")
        finally:
            if not self.meter:
                self.stop_record()
                self.polarity_warning.hide()
                self.controls(False)
                self.status.setText("Disconnected")
                for label in self.values.values():
                    label.setText("—")
            self.tabs.setEnabled(True)
            self.connect_button.setEnabled(True)

    def retry_unavailable(self):
        self.sensor_errors.clear()
        if self.meter:
            self.meter.retry_electrical()
        self.sensors.retry.setEnabled(False)

    async def poll(self):
        electrical_fault = False
        paused = False
        while self.meter:
            self.meter.session.check_connection()
            recording = self.recording
            channels = {trace.channel.currentData() for trace in self.graphs.traces}
            cycle = await self.meter.read_cycle(
                self.sensors.enabled_groups(), channels, self.sensor_errors
            )
            # A link which repeatedly drops on its first reading still backs off.
            self.retries = 0
            unavailable = cycle.sample.volts is None
            if unavailable != electrical_fault:
                self.message.setText(
                    "Electrical snapshot unavailable • check INA226 and NTC. Other sensors continue."
                    if unavailable
                    else "Electrical measurements resumed"
                )
                electrical_fault = unavailable
            if self.meter.electrical_paused and not paused:
                self.message.setText(
                    "Electrical polling paused • Sensors → Retry unavailable"
                )
            paused = self.meter.electrical_paused
            self.sensors.retry.setEnabled(bool(self.sensor_errors) or unavailable)
            self.sensors.show_readings(cycle.sample.extra, cycle.failures)
            self.show_sample(
                cycle.sample, cycle.received - self.start, cycle.utc, recording
            )
            await asyncio.sleep(int(self.rate.currentText().split()[0]) / 1000)

    def audio_gap(self):
        # Represent the interruption even on frozen plots and in an open PC CSV.
        self.sensors.show_readings({}, [])
        self.message.setText("Measurement polling paused for audio capture")
        self.measurement_gap("PAUSED")

    def measurement_gap(self, reason):
        gap = Sample(*(None,) * len(ELECTRICAL), current_polarity=reason)
        self.show_sample(
            gap,
            time.monotonic() - self.start,
            datetime.now(UTC).isoformat(),
            self.recording,
        )

    def show_sample(self, sample, elapsed, utc, recording):
        warning = {
            "UNCERTAIN": "⚠ Current polarity changed during sampling. The sign of this reading is uncertain.",
            "FALLBACK": "⚠ FALLBACK • Current polarity is assumed. The reported sign may be wrong.",
            "PENDING": "Current polarity detection is pending. Signed current is unavailable.",
            "UNKNOWN": "Current polarity unverified • The meter did not report direction status.",
        }.get(sample.current_polarity, "")
        if (
            sample.current_polarity != "PAUSED"
            and not sample.current_polarity.startswith("DIRECTION_REQUEST_")
        ):
            self.polarity_warning.setText(warning)
            self.polarity_warning.setVisible(bool(warning))
        mins, seconds = divmod(int(elapsed), 60)
        self.elapsed.setText(f"Session   {mins // 60:02}:{mins % 60:02}:{seconds:02}")
        self.graphs.append(elapsed, sample)
        for key, label in self.values.items():
            value = getattr(sample, key)
            label.setText("—" if value is None else f"{value:.{METRICS[key][3]}f}")
        if recording is not None and recording is self.recording:
            try:
                self.writer.writerow([utc, *sample.csv_values()])
                self.recording.flush()
                self.rows += 1
                self.record.setText(f"Stop CSV  •  {self.rows}")
            except OSError as exc:
                self.message.setText(str(exc))
                self.connection_event(f"CSV recording stopped • {exc}")
                self.stop_record()

    async def export_graph(self, kind):
        # Capture before opening the dialog while acquisition continues.
        low, high = self.graphs.master.viewRange()[0]
        points = self.graphs.visible_cycles(low, high)
        if not points:
            raise ValueError("No samples in this time range.")
        image = self.graphs.panel.grab() if kind == "png" else None
        path = await self.destination(
            datetime.now().strftime(f"{self.board_name}-view-%Y%m%d-%H%M%S.") + kind
        )
        if path:
            if image is not None:
                buffer = QBuffer()
                if not buffer.open(QIODevice.WriteOnly) or not image.save(
                    buffer, "PNG"
                ):
                    raise OSError("Could not encode graph image")
                publish(path, bytes(buffer.data()))
            else:
                stream = io.StringIO(newline="")
                writer = csv.writer(stream)
                writer.writerow(["elapsed_s", *CSV_FIELDS])
                writer.writerows(
                    (t, *sample.csv_values(t, low, high)) for t, sample in points
                )
                publish(path, stream.getvalue().encode("utf8"))
            self.message.setText(f"Exported graph view to {path}")

    async def dialog(self, box):
        # A nested Qt exec() would re-enter asyncio while BLE is active.
        future = asyncio.get_running_loop().create_future()
        box.finished.connect(
            lambda result: None if future.done() else future.set_result(result)
        )
        box.open()
        try:
            return await future
        finally:
            box.hide()
            box.deleteLater()

    async def destination(self, name):
        box = W.QFileDialog(self, "Save file")
        box.setOption(W.QFileDialog.DontUseNativeDialog)
        box.setAcceptMode(W.QFileDialog.AcceptSave)
        box.setOption(W.QFileDialog.DontConfirmOverwrite)
        box.selectFile(name)
        if await self.dialog(box):
            path = Path(box.selectedFiles()[0])
            if path.exists():
                raise ValueError("File already exists. Choose a new filename.")
            return path

    def toggle_record(self):
        if self.recording:
            self.stop_record()
        else:
            self.run(self.start_record)

    async def start_record(self):
        path = await self.destination(
            datetime.now().strftime(f"{self.board_name}-%Y%m%d-%H%M%S.csv")
        )
        if path:
            try:
                self.recording = path.open("x", encoding="utf8", newline="")
                self.writer = csv.writer(self.recording)
                self.writer.writerow(["utc", *CSV_FIELDS])
                self.recording.flush()
                self.rows = 0
                self.record.setCheckable(True)
                self.record.setChecked(True)
                self.record.setText("Stop CSV")
                self.message.setText(f"Recording to {path}")
            except OSError:
                self.stop_record()
                raise

    def stop_record(self):
        if self.recording:
            file, self.recording = self.recording, None
            if self.recovery:
                self.record.setEnabled(False)
            self.record.setCheckable(False)
            self.record.setText("Record CSV…")
            try:
                file.close()
                if self.message.text().startswith("Recording to"):
                    self.message.setText(f"Saved {self.rows} rows to {file.name}")
            except OSError as exc:
                self.message.setText(str(exc))

    def update_download(self, item):
        binary = item is not None and item.data(Qt.UserRole)[0] in (
            "meas.bin",
            "meas.old",
        )
        self.convert.setEnabled(binary)
        self.save.setText(
            "Download CSV…"
            if binary and self.convert.isChecked()
            else "Download original…"
        )

    async def list_files(self):
        self.files.clear()
        self.save.setEnabled(False)
        logs = await self.meter.files()
        for name, size in logs.items():
            item = W.QListWidgetItem(f"{name}     •     {size:,} bytes")
            item.setData(Qt.UserRole, (name, size))
            self.files.addItem(item)
        self.files.setCurrentRow(0)
        self.save.setEnabled(bool(logs))
        self.message.setText(f"{len(logs)} files returned by the device")

    async def download(self):
        item = self.files.currentItem()
        if not item:
            return
        name, size = item.data(Qt.UserRole)
        if self.tools.busy:
            raise ValueError("Wait for the device operation to finish.")
        convert = self.convert.isEnabled() and self.convert.isChecked()
        path = await self.destination(name + ".csv" if convert else name)
        if not path:
            return

        self.refresh.setEnabled(False)
        self.save.setEnabled(False)
        self.tools.actions.setEnabled(False)
        self.tools.trace_panel.setEnabled(False)
        self.tools.info.setEnabled(False)
        self.tools.sync.setEnabled(False)
        self.pages.setEnabled(False)
        self.read_settings.setEnabled(False)
        self.progress.setRange(0, 2 * size + 1)
        self.progress.setValue(0)
        try:
            data = await self.meter.download(name, size, self.progress.setValue)
            if convert:
                data = await asyncio.to_thread(recording_csv, data)
            publish(path, data)
            self.progress.setValue(self.progress.maximum())
            self.message.setText(f"Saved {len(data):,} bytes to {path}")
        finally:
            self.tools.actions.setEnabled(True)
            self.tools.trace_panel.setEnabled(True)
            self.tools.info.setEnabled(True)
            self.tools.sync.setEnabled(True)
            self.pages.setEnabled(True)
            self.read_settings.setEnabled(True)
            self.refresh.setEnabled(True)
            self.save.setEnabled(True)

    def update_readback(self, key, value):
        # Refresh the actual state without changing a pending edit.
        self.loaded[key] = value
        if key in (REMOTE, SCREEN):
            self.lock_status.setText("Last lock reasons · " + self.meter.lock_reason)
        if SETTINGS[key].choices == SWITCH:
            value = self.options[key][0].itemText(int(value))
        self.readbacks[key].setText(value)

    def display_setting(self, key, value):
        self.update_readback(key, value)
        select, apply = self.options[key]
        if key in (THEME, "DISP:HOME"):
            select.clear()
            select.addItems(self.meter.choices(key))
        if SETTINGS[key].choices == SWITCH:
            select.setCurrentIndex(int(value))
        else:
            select.setCurrentText(value)
        select.setEnabled(True)
        apply.setEnabled(True)

    async def read_for_apply(self, key):
        try:
            current = await self.meter.setting(key)
        except ValueError:
            self.loaded.pop(key, None)
            self.readbacks[key].setText("Unavailable")
            raise
        self.update_readback(key, current)
        return current

    async def check_change(self, key, value):
        current = await self.read_for_apply(key)
        if current == value:
            self.message.setText(f"Meter already reports {key} {value}. No write sent.")
            return False
        if (
            key in (REMOTE, SCREEN)
            and value == "1"
            and self.meter.lock_reason != "NONE"
        ):
            raise ValueError(
                f"Release the active lock first ({self.meter.lock_reason})."
            )
        if key == "SENS:VIB:THR":
            scale = await self.read_for_apply("SENS:VIB:RANG")
            if int(value) > 1000 * int(scale):
                raise ValueError("Threshold exceeds the current vibration range.")
        elif key == "SENS:MIC:LIM:LOW":
            high = await self.read_for_apply("SENS:MIC:LIM:HIGH")
            if int(value) >= int(high):
                raise ValueError("Low boundary must be below high.")
        elif key == "SENS:MIC:LIM:HIGH":
            low = await self.read_for_apply("SENS:MIC:LIM:LOW")
            if int(value) <= int(low):
                raise ValueError("High boundary must be above low.")
        return True

    async def load_settings(self):
        group = self.group.currentText()
        self.pages.setEnabled(False)
        self.read_settings.setEnabled(False)
        self.group.setEnabled(False)
        missing = []
        if group == "Locks":
            self.lock_status.setText("Last lock reasons · —")
        try:
            for key in GROUPS[group]:
                try:
                    self.display_setting(key, await self.meter.setting(key))
                except ValueError:
                    missing.append(key)
                    self.loaded.pop(key, None)
                    self.readbacks[key].setText("Unavailable")
                    for widget in self.options[key]:
                        widget.setEnabled(False)
            self.message.setText(
                "Unavailable: " + ", ".join(missing)
                if missing
                else f"{group} settings loaded"
            )
        finally:
            self.pages.setEnabled(True)
            self.group.setEnabled(True)
            self.read_settings.setEnabled(True)

    async def apply_setting(self, key):
        if self.write_lock.locked():
            raise ValueError(
                "A device change is in progress. Try again when it finishes."
            )
        async with self.write_lock:
            await self._apply_setting(key)

    async def _apply_setting(self, key):
        select, _ = self.options[key]
        spec = SETTINGS[key]
        value = (
            str(select.currentIndex())
            if spec.choices == SWITCH
            else select.currentText()
        )
        requested = select.currentText()
        self.pages.setEnabled(False)
        self.read_settings.setEnabled(False)
        self.group.setEnabled(False)
        try:
            if not await self.check_change(key, value):
                return
            if not await self.confirm_change(key, value, requested):
                return
            # Keep complete measurement cycles on either side of the mode change.
            guard = self.meter.acquisition if key == DIRECTION else nullcontext()
            async with guard:
                # The operator may have changed the instrument during confirmation.
                if not await self.check_change(key, value):
                    return
                if key == DIRECTION:
                    # Even a failed readback can follow a successful write.
                    self.measurement_gap(f"DIRECTION_REQUEST_{value}")
                await self.write_setting(key, value)
        finally:
            self.pages.setEnabled(True)
            self.read_settings.setEnabled(True)
            self.group.setEnabled(True)

    async def confirm_change(self, key, value, requested):
        warning = ""
        command = self.meter.setting_command(key, value)
        if key == SCREEN and value == "1":
            warning = f"\nThis survives disconnect. {self.meter.board.screen_unlock} to unlock locally."
        if key == REMOTE and value == "1":
            warning = f"\nThis locks local controls until BLE disconnect. {self.meter.board.remote_unlock} to unlock locally."
        if key == DIRECTION:
            warning = "\nThis can change the sign of recorded current. Graphs and PC CSV will mark the request. Verify with a known load."
        if key.startswith("DATA:LOG:"):
            warning = "\nCIRC can overwrite meas.old. Event mirroring can overwrite events.old."
        if key == "SENS:VIB:RANG":
            warning = "\nThis clears the vibration FIFO and may reduce its threshold."
        if key == "SENS:MIC:STATE" and value == "1":
            warning = "\nThis turns on the meter’s microphone."
        box = W.QMessageBox(
            W.QMessageBox.Question,
            "Change instrument setting",
            f"{SETTINGS[key].label}   {self.readbacks[key].text()} → {requested}\nSend {command} to {self.status.text()}?{warning}",
            W.QMessageBox.Yes | W.QMessageBox.Cancel,
            self,
        )
        box.setDefaultButton(W.QMessageBox.Cancel)
        return await self.dialog(box) == W.QMessageBox.Yes

    async def write_setting(self, key, value):
        try:
            self.display_setting(key, await self.meter.setting(key, value))
            if key == "SENS:VIB:RANG":
                self.display_setting(
                    "SENS:VIB:THR", await self.meter.setting("SENS:VIB:THR")
                )
            self.message.setText(f"Verified {key} {value}")
        except ValueError:
            self.message.setText(
                "Readback failed. Read the group again before editing."
            )
            for item in GROUPS[self.group.currentText()]:
                self.loaded.pop(item, None)
                self.readbacks[item].setText("—")
                for widget in self.options[item]:
                    widget.setEnabled(False)

    async def ask(self):
        cmd = self.command.text().strip()
        reply = await self.meter.query(cmd)
        self.output.appendPlainText(f"> {cmd}\n{reply or '[empty reply]'}")

    def closeEvent(self, event):
        if not self.done.is_set():
            event.ignore()
            if not self.closing:
                self.closing = True
                self.setEnabled(False)
                asyncio.create_task(self.shutdown())

    async def shutdown(self):
        if self.disconnecting:
            await asyncio.gather(*self.jobs, return_exceptions=True)
        elif self.meter:
            await self.disconnect()
        else:
            for task in self.jobs:
                task.cancel()
            await asyncio.gather(*self.jobs, return_exceptions=True)
        await asyncio.gather(*self.scan_jobs, return_exceptions=True)
        self.done.set()
        self.close()


async def smoke_test(window):
    """Exercise the packaged Qt event loop and simulator without hardware."""
    try:
        async with asyncio.timeout(15):
            while not window.graphs.history:
                await asyncio.sleep(0.05)
            if not window.values["amps"].text().startswith("-"):
                raise RuntimeError("Missing simulator current reading")
    finally:
        window.close()
        await window.done.wait()


def main():
    if "--version" in sys.argv:
        if sys.stdout is not None:
            print(f"{APP_NAME} {__version__}")
        return
    app = W.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    window = Window()
    window.show()
    smoke = "--smoke-test" in sys.argv
    demo = next((name for name in BOARDS if f"--demo-{name.lower()}" in sys.argv), None)
    if smoke or "--demo" in sys.argv or demo:
        if demo:
            window.demo_model.setCurrentText(demo)
        window.mode.setCurrentIndex(2)
        QTimer.singleShot(0, window.connect_button.click)
    else:
        QTimer.singleShot(0, window.start_scan)
    with loop:
        loop.run_until_complete(smoke_test(window) if smoke else window.done.wait())
