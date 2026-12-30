"""Linked elapsed-time traces. Freezing the view never stops acquisition."""

from bisect import bisect_left, bisect_right
from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, Signal

from .measurements import CHANNELS as SENSOR_CHANNELS

MAX_GRAPHS = 9

METRICS = {
    "volts": ("Voltage", "V", "#6ae2cb", 6),
    "amps": ("Current", "A", "#81bcff", 6),
    "watts": ("Power", "W", "#ffc67a", 6),
    "watt_hours": ("Energy", "Wh", "#cbb4ff", 6),
    "ohms": ("Resistance", "Ω", "#ff9c95", 4),
    "celsius": ("Temperature", "°C", "#e3eaf3", 1),
}
CHANNELS = {
    **METRICS,
    "amp_hours": ("Charge", "Ah", "#d4eb81", 6),
    "dp_volts": ("USB D+", "V", "#ff97ce", 4),
    "dm_volts": ("USB D−", "V", "#7ee4ff", 4),
    **SENSOR_CHANNELS,
}
WINDOWS = {
    "10 s": 10,
    "30 s": 30,
    "1 min": 60,
    "5 min": 300,
    "15 min": 900,
    "1 hour": 3600,
    "All": None,
}


def bounds(values, zero):
    low, high = values.min(), values.max()
    if zero:
        low, high = min(low, 0), max(high, 0)
    pad = (high - low) * 0.08 or max(abs(low) * 0.01, 0.001)
    return low - pad, high + pad


class Trace(W.QWidget):
    def __init__(self, index):
        super().__init__()
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = W.QHBoxLayout()
        layout.addLayout(header)
        self.key = None
        self.channel = W.QComboBox()
        self.channel.setMaxVisibleItems(14)
        for key, (title, unit, *_) in CHANNELS.items():
            self.channel.addItem(f"{title}  ·  {unit}", key)
        self.channel.setCurrentIndex(index)
        header.addWidget(self.channel)
        self.cursor = W.QLabel()
        self.cursor.setMinimumWidth(222)
        header.addSpacing(10)
        header.addWidget(self.cursor)
        header.addStretch()
        self.stats = W.QLabel()
        self.stats.setObjectName("muted")
        self.header = header
        self.outer = layout
        header.addWidget(self.stats)
        self.chart = pg.PlotWidget(background="#101c27")
        self.chart.getAxis("bottom").setTextPen("#a9bed1")
        for axis in ("bottom", "left"):
            self.chart.getAxis(axis).setPen("#537088")
        self.chart.setMinimumHeight(98)
        self.chart.setMenuEnabled(False)
        self.chart.hideButtons()
        self.chart.getAxis("left").setWidth(88)
        self.chart.getAxis("left").enableAutoSIPrefix(False)
        self.chart.getAxis("bottom").enableAutoSIPrefix(False)
        self.chart.setLabel("bottom", "Elapsed", units="s")
        self.view = self.chart.getViewBox()
        self.view.disableAutoRange()
        self.curve = self.chart.plot()
        self.marker = pg.InfiniteLine(angle=90, movable=False, pen="#afbcc9")
        self.chart.addItem(self.marker, ignoreBounds=True)
        self.marker.hide()
        layout.addWidget(self.chart, 1)

    def update_data(self, points):
        key = self.channel.currentData()
        _, self.unit, color, self.digits = CHANNELS[key]
        if self.key != key:
            self.key = key
            self.channel.setStyleSheet(f"color:{color};padding:3px 8px")
            self.cursor.setStyleSheet(f"color:{color}")
            self.chart.getAxis("left").setTextPen(color)
        self.times = [t + s.offset(key) for t, s in points]
        self.values = np.array([s.reading(key) for _, s in points], dtype=float)
        self.curve.setData(
            self.times,
            self.values,
            pen=pg.mkPen(color, width=2),
            connect="finite",
            antialias=len(self.times) < 2000,
            symbol="o"
            if len(self.times) == 1 and np.isfinite(self.values[0])
            else None,
            symbolSize=5,
            symbolBrush=color,
        )
        self.inspect(None, None)

    def summarize(self, visible, scale, zero):
        values = self.values[visible]
        values = values[np.isfinite(values)]
        if not len(values):
            self.stats.setText("No valid samples")
            return
        self.stats.setText(
            "     ".join(
                f"{label}  {value:.{self.digits}f}"
                for label, value in (
                    ("Min", values.min()),
                    ("Mean", values.mean()),
                    ("Max", values.max()),
                )
            )
        )
        if scale:
            self.view.setYRange(*bounds(values, zero), padding=0)

    def inspect(self, index, t):
        self.marker.setVisible(index is not None)
        if index is None:
            self.cursor.clear()
            return
        self.marker.setPos(t)
        value = self.values[index]
        text = f"{value:.{self.digits}f} {self.unit}" if np.isfinite(value) else "—"
        self.cursor.setText(f"{t:.3f} s   /   {text}")


class Graphs(W.QWidget):
    export = Signal(str)

    def __init__(self):
        super().__init__()
        self.history = deque(maxlen=14400)
        self.points = []
        self.times = []
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        toolbar = W.QHBoxLayout()
        layout.addLayout(toolbar)
        self.count = W.QComboBox()
        self.count.addItems([str(i + 1) for i in range(MAX_GRAPHS)])
        self.count.setCurrentIndex(1)
        toolbar.addWidget(W.QLabel("Graphs"))
        toolbar.addWidget(self.count)
        self.window = W.QComboBox()
        self.window.addItems(WINDOWS)
        self.window.setCurrentText("1 min")
        self.pause = W.QPushButton("Freeze")
        self.pause.setCheckable(True)
        self.pause.setMinimumWidth(105)
        self.expand = W.QCheckBox("Hide cards")
        self.pause.setToolTip(
            "Hold the graph while readings and CSV recording continue"
        )
        self.fit = W.QPushButton("Fit")
        self.grid = W.QCheckBox("Grid")
        self.grid.setChecked(True)
        self.zero = W.QCheckBox("Include zero")
        self.zero.setToolTip(
            "Include 0 in each vertical range. Measurements are unchanged."
        )
        for widget in (
            W.QLabel("Window"),
            self.window,
            self.pause,
            self.fit,
            self.grid,
            self.zero,
            self.expand,
        ):
            toolbar.addWidget(widget)
        toolbar.addStretch()
        self.save = W.QPushButton("Export…")
        menu = W.QMenu(self.save)
        for label, kind in [
            ("Graph image (.png)", "png"),
            ("Visible samples (.csv)", "csv"),
        ]:
            menu.addAction(label, lambda checked=False, k=kind: self.export.emit(k))
        self.save.setMenu(menu)
        toolbar.addWidget(self.save)
        self.panel = W.QWidget()
        scroll = W.QScrollArea()
        scroll.setFrameShape(W.QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(265)
        scroll.setWidget(self.panel)
        layout.addWidget(scroll, 1)
        self.stack = W.QGridLayout(self.panel)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setHorizontalSpacing(18)
        self.stack.setColumnStretch(0, 1)
        self.stack.setColumnStretch(1, 1)
        self.slots = [Trace(i) for i in range(MAX_GRAPHS)]
        self.master = self.slots[0].view
        self.syncing = False
        for trace in self.slots:
            trace.chart.scene().sigMouseMoved.connect(
                lambda pos, tr=trace: self.hover(tr, pos)
            )
            trace.view.sigRangeChangedManually.connect(self.hold)
            trace.channel.currentIndexChanged.connect(self.render)
            trace.view.sigXRangeChanged.connect(self.sync_range)
        self.count.currentIndexChanged.connect(self.set_count)
        self.set_count()
        self.pause.toggled.connect(self.freeze)
        self.window.currentIndexChanged.connect(self.reset_range)
        self.fit.clicked.connect(self.reset_range)
        self.zero.toggled.connect(lambda: self.update_stats(scale=True))
        self.grid.toggled.connect(self.toggle_grid)
        self.toggle_grid(True)
        self.render()

    def sync_range(self, source, limits):
        if self.syncing or source not in [tr.view for tr in self.traces]:
            return
        self.syncing = True
        try:
            for trace in self.traces:
                if trace.view is not source:
                    trace.view.setXRange(*limits, padding=0)
        finally:
            self.syncing = False
        self.update_stats()

    def set_count(self):
        size = self.count.currentIndex() + 1
        self.traces = self.slots[:size]
        compact = size >= 3
        height = 165 if compact else 152
        for trace in self.slots:
            self.stack.removeWidget(trace)
            trace.hide()
        for i, trace in enumerate(self.traces):
            span = 2 if not compact or (i == size - 1 and size % 2) else 1
            self.stack.addWidget(
                trace, i // 2 if compact else i, i % 2 if compact else 0, 1, span
            )
            trace.setMinimumHeight(height)
            trace.outer.removeWidget(trace.stats)
            trace.header.removeWidget(trace.stats)
            if compact:
                trace.outer.insertWidget(1, trace.stats)
            else:
                trace.header.addWidget(trace.stats)
            trace.chart.showAxis("bottom", compact or i == size - 1)
            trace.chart.getAxis("bottom").showLabel(not compact and i == size - 1)
            trace.show()
        self.panel.setMinimumHeight(((size + 1) // 2 if compact else size) * height)
        self.toggle_grid(self.grid.isChecked())
        self.render()
        self.sync_range(self.master, self.master.viewRange()[0])

    def toggle_grid(self, enabled):
        for trace in self.traces:
            trace.chart.showGrid(x=enabled, y=enabled, alpha=0.2)

    def set_board(self, board):
        for trace in self.slots:
            channel = trace.channel
            for key in ("dp_volts", "dm_volts"):
                index = channel.findData(key)
                channel.model().item(index).setEnabled(board.usb_data)
                channel.setItemData(
                    index,
                    "" if board.usb_data else f"{board.name} has no USB data inputs",
                    Qt.ToolTipRole,
                )
                if not board.usb_data and channel.currentIndex() == index:
                    channel.setCurrentIndex(0 if key == "dp_volts" else 1)

    def clear(self):
        self.history.clear()
        self.pause.setChecked(False)
        self.render()

    def append(self, t, sample):
        self.history.append((t, sample))
        if not self.pause.isChecked():
            self.render()

    def hold(self):
        self.pause.setChecked(True)

    def freeze(self, paused):
        self.pause.setText("Resume" if paused else "Freeze")
        if not paused:
            self.render()

    def render(self):
        live = not self.pause.isChecked()
        if live:
            self.points = list(self.history)
            self.times = [t for t, _ in self.points]
        self.save.setEnabled(bool(self.points))
        self.pause.setEnabled(bool(self.points))
        for trace in self.traces:
            trace.update_data(self.points)
        if live:
            self.reset_range()
        else:
            self.update_stats(scale=True)
        for trace in self.traces:
            if trace.chart.underMouse():
                pos = trace.chart.viewport().mapFromGlobal(trace.chart.cursor().pos())
                self.hover(trace, trace.chart.mapToScene(pos))

    def reset_range(self):
        if self.times:
            end = self.times[-1] + max(
                (self.points[-1][1].offsets or {}).values(), default=0.0
            )
            span = WINDOWS[self.window.currentText()]
            start = max(self.times[0], end - span) if span else self.times[0]
            self.master.setXRange(start, max(start + 1, end), padding=0)
        self.update_stats(scale=True)

    def visible(self, times=None):
        low, high = self.master.viewRange()[0]
        if times is None:
            times = self.times
        return slice(bisect_left(times, low), bisect_right(times, high))

    def visible_cycles(self, low, high):
        # Serialized queries mean only the preceding cycle can overlap the left edge.
        first = bisect_left(self.times, low)
        if first:
            t, previous = self.points[first - 1]
            if any(low <= t + dt <= high for dt in (previous.offsets or {}).values()):
                first -= 1
        return self.points[first : bisect_right(self.times, high)]

    def update_stats(self, *_, scale=False):
        for trace in self.traces:
            trace.summarize(self.visible(trace.times), scale, self.zero.isChecked())

    def hover(self, trace, pos):
        if not self.times or trace not in self.traces:
            return
        x = trace.view.mapSceneToView(pos).x()
        for item in self.traces:
            times = item.times
            visible = self.visible(times)
            if visible.start == visible.stop:
                item.inspect(None, None)
                continue
            idx = bisect_left(times, x, visible.start, visible.stop)
            if idx == visible.stop or (
                idx > visible.start and x - times[idx - 1] < times[idx] - x
            ):
                idx -= 1
            item.inspect(idx, times[idx])
