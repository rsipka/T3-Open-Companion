"""Opt-in instrument measurements and the firmware's 32-band spectrum."""

import pyqtgraph as pg
from PySide6 import QtWidgets as W

from .measurements import BANDS, CHANNELS, GROUPS, timestamp

LABELS = {
    "orientation": "Attitude",
    "reference": "Reference",
    "zone": "Zone",
    "audio_rate_hz": "Audio rate · Hz",
    "voltage_peak_ms": "Peak voltage time",
    "current_peak_ms": "Peak current time",
    "current_zero_ms": "Last zero",
    "configured_hz": "Configured · Hz",
    "period_us": "Period · µs",
    "loop_max_us": "Loop max · µs",
    "yield_count": "Yields",
}
NOTES = {
    "Ripple": "Separate captures for amplitude and frequency. The firmware’s amplitude scale is unverified. Weak signals may return 0 Hz.",
    "Environment": "Altitude uses the meter’s pressure reference. A missing barometer leaves both readings blank.",
    "Motion": "Acceleration is in mg. REL1 uses the meter’s tare. Roll is unavailable near vertical.",
    "Vibration": "100 ms vibration window. Enable the vibration monitor under Instrument to see RMS and peak.",
    "Audio": "Enable the microphone under Instrument for relative levels and spectrum. No audio is recorded.",
    "Session": "Instrument extrema and timers cover the meter session, independent of graph history. Peak current is an absolute magnitude.",
}


class Sensors(W.QWidget):
    def __init__(self):
        super().__init__()
        layout = W.QVBoxLayout(self)
        layout.addWidget(
            W.QLabel(
                "Choose groups to sample and log. Live graphs also request their selected channels."
            )
        )
        toggles = W.QHBoxLayout()
        layout.addLayout(toggles)
        self.checks = {}
        self.retry = W.QPushButton("Retry unavailable")
        self.retry.setEnabled(False)
        toggles.addWidget(self.retry)
        self.pages = W.QTabWidget()
        layout.addWidget(self.pages, 1)
        self.labels = {}
        for i, (name, commands) in enumerate(GROUPS.items()):
            check = W.QCheckBox(name)
            toggles.addWidget(check)
            self.checks[name] = check
            check.toggled.connect(
                lambda enabled, index=i: (
                    self.pages.setCurrentIndex(index) if enabled else None
                )
            )
            page = W.QWidget()
            self.pages.addTab(page, name)
            box = W.QVBoxLayout(page)
            note = W.QLabel(NOTES[name])
            note.setWordWrap(True)
            box.addWidget(note)
            grid = W.QGridLayout()
            box.addLayout(grid)
            keys = [
                k
                for fields in commands.values()
                for k in fields
                if k not in BANDS and not k.endswith("_synced")
            ]
            columns = {"Audio": 4, "Motion": 3, "Session": 4}.get(name, 2)
            for j, key in enumerate(keys):
                card = W.QFrame()
                card.setStyleSheet("background:#192632;border-radius:6px")
                inner = W.QVBoxLayout(card)
                title, unit, color, _ = CHANNELS.get(
                    key, (LABELS.get(key), "", "#81bcff", 0)
                )
                inner.addWidget(W.QLabel(f"{title}   /   {unit}" if unit else title))
                label = W.QLabel("—")
                label.setStyleSheet(
                    f"font-size:{15 if name == 'Session' else 20}px;color:{color};font-weight:600"
                )
                self.labels[key] = label
                inner.addWidget(label)
                grid.addWidget(card, j // columns, j % columns)
                grid.setColumnStretch(j % columns, 1)
            if name == "Audio":
                self.plot = pg.PlotWidget(background="#101820")
                self.plot.setMenuEnabled(False)
                self.plot.setMouseEnabled(x=False, y=False)
                self.plot.setLabel("left", "Relative", "%")
                self.plot.setYRange(0, 100, padding=0)
                self.plot.showGrid(y=True, alpha=0.2)
                self.bars = pg.BarGraphItem(
                    x=list(range(32)),
                    height=[0] * 32,
                    width=0.8,
                    brush="#6ae2cb",
                    pen=None,
                )
                self.plot.addItem(self.bars)
                box.addWidget(self.plot, 1)
            else:
                box.addStretch()
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.last_rate = -1
        self.show_readings({}, [])

    def enabled_groups(self):
        return {name for name, check in self.checks.items() if check.isChecked()}

    def show_readings(self, data, failures):
        for key, label in self.labels.items():
            value = data.get(key)
            text = "—"
            if value is not None:
                if key.endswith("_ms"):
                    text = timestamp(value, data[key[:-3] + "_synced"])
                    if text.endswith(" UTC"):
                        text = text.replace(" ", "\n", 1)
                elif key in CHANNELS:
                    text = f"{value:.{CHANNELS[key][3]}f}"
                elif key == "audio_rate_hz":
                    text = f"{value:.0f}"
                elif key == "reference":
                    text = "Relative" if value == "REL1" else "Absolute"
                else:
                    text = str(value)
            label.setText(text)
        rate = data.get("audio_rate_hz")
        spectrum = [data.get(k) for k in BANDS]
        valid = all(n is not None for n in spectrum)
        self.bars.setVisible(valid)
        width = rate / 64 if rate else 1
        if rate != self.last_rate:
            self.last_rate = rate
            self.plot.setLabel(
                "bottom", "Frequency" if rate else "Band", units="Hz" if rate else ""
            )
            self.plot.setXRange(0, 32 * width, padding=0)
        if valid:
            self.bars.setOpts(
                x=[(i + 0.5) * width for i in range(32)],
                width=0.83 * width,
                height=spectrum,
            )
        if failures:
            self.status.setText("Unavailable  ·  " + ", ".join(failures))
        elif data:
            self.status.setText(
                "Sampling selected channels   ·   Each extra query adds to the poll time"
            )
        else:
            self.status.setText("Select a checkbox above to start sampling that group.")
