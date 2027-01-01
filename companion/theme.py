"""Application identity and desktop palette."""

import platform
import sys
from itertools import pairwise

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from . import APP_NAME, FIRMWARE_TARGET, __version__


def mark():
    tile = QPixmap(96, 96)
    tile.fill(Qt.transparent)
    painter = QPainter(tile)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#62e2cb"))
    painter.drawRoundedRect(0, 0, 96, 96, 24, 24)
    painter.setPen(QPen(QColor("#09252b"), 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    points = [(15, 51), (30, 51), (40, 22), (55, 74), (66, 44), (81, 44)]
    for a, b in pairwise(points):
        painter.drawLine(*a, *b)
    painter.end()
    return QIcon(tile)


def about(window):
    box = W.QDialog(window)
    box.setWindowTitle("About " + APP_NAME)
    box.setMinimumWidth(420)
    layout = W.QVBoxLayout(box)
    layout.setContentsMargins(24, 22, 24, 22)
    layout.setSpacing(16)
    heading = W.QLabel(f"{APP_NAME}   v{__version__}")
    heading.setObjectName("title")
    layout.addWidget(heading)
    details = [
        ("Application", __version__),
        ("License", "AGPL-3.0-or-later"),
        ("Firmware target", f"T3 Open v{FIRMWARE_TARGET} · XT369P / B50 branches"),
        ("Connected instrument", window.status.text() if window.meter else "None"),
        ("Platform", f"{platform.system()} {platform.machine()}"),
        ("Runtime", f"Python {platform.python_version()}   ·   Qt {qVersion()}"),
        (
            "Installation",
            "Native bundle" if getattr(sys, "frozen", False) else "Python environment",
        ),
    ]
    form = W.QFormLayout()
    form.setVerticalSpacing(12)
    form.setHorizontalSpacing(22)
    layout.addLayout(form)
    for key, value in details:
        label = W.QLabel()
        label.setTextFormat(Qt.PlainText)
        label.setText(value)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(key, label)
    actions = W.QDialogButtonBox(W.QDialogButtonBox.Close)
    actions.rejected.connect(box.reject)
    copy = actions.addButton("Copy version info", W.QDialogButtonBox.ActionRole)
    copy.setToolTip("Excludes instrument identity and serial number")

    def copy_info():
        W.QApplication.clipboard().setText(
            APP_NAME
            + "\n"
            + "\n".join(
                f"{key}  {value}"
                for key, value in details
                if key != "Connected instrument"
            )
        )
        copy.setText("Copied")

    copy.clicked.connect(copy_info)
    layout.addWidget(actions)
    box.setAttribute(Qt.WA_DeleteOnClose)
    box.open()


STYLE = """
QWidget {background:#0d151e;color:#e0e9f2;font-size:14px;selection-background-color:#246058;selection-color:white}
QLabel {background:transparent}
QLabel#title {font-size:20px;font-weight:700;color:#f2f7fc}
QLabel#muted {color:#9eafbf;font-size:13px}
QLabel#foot {color:#b4c6d6;padding:4px 0}
QFrame#metric {background:#162431;border:1px solid #293d4d;border-radius:9px}
QTabWidget::pane {border:1px solid #293c4b;border-radius:8px}
QTabBar::tab {border:0;border-bottom:2px solid transparent;padding:10px 16px;color:#aabdcf;font-weight:500}
QTabBar::tab:hover {background:#152631;color:#ffffff}
QTabBar::tab:selected {border-bottom:2px solid #62e2cb;background:#142b31;color:#74ead3}
QPushButton,QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QPlainTextEdit,QListWidget,QTableWidget {
    background:#182634;border:1px solid #34495c;border-radius:6px;padding:6px 9px}
QPushButton {padding:7px 14px;font-weight:600}
QPushButton:hover,QComboBox:hover {background:#243a4c;border-color:#587993}
QPushButton:pressed,QPushButton:checked {background:#214849;color:#a4f5e5}
QPushButton#primary:enabled {background:#62e2cb;color:#0a2329;border-color:#62e2cb;padding:7px 14px}
QPushButton#primary:hover {background:#92efdc}
QPushButton#primary[online="true"] {background:#192a37;color:#d8e6f4;border-color:#445e71}
QPushButton#version {color:#abd2df;background:#162633;font-size:12px;padding:4px 9px}
QPushButton#version:hover {color:#62e2cb;border-color:#62e2cb}
QPushButton#record:checked {background:#42252c;color:#ffb1ab;border-color:#a44a52}
QPushButton:focus,QComboBox:focus,QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus {border-color:#62e2cb}
QCheckBox {spacing:6px}
QCheckBox::indicator:unchecked {width:13px;height:13px;border:1px solid #71869a;border-radius:3px;background:#142431}
QCheckBox::indicator:checked {width:13px;height:13px;border:1px solid #62e2cb;border-radius:3px;background:#62e2cb}
QCheckBox:checked {color:#81ead7}
QCheckBox::indicator:hover {border-color:#b4faeb}
QWidget:disabled {color:#8396a9}
QComboBox QAbstractItemView,QMenu {background:#172737;color:#e1eaf2;border:1px solid #364d61;padding:4px}
QMenu::item {padding:7px 22px}
QMenu::item:selected,QListWidget::item:selected {background:#23536a}
QListWidget::item {padding:10px}
QHeaderView::section {background:#223444;color:#bdcede;padding:7px;border:0}
QTableWidget {gridline-color:#2b4051;padding:1px}
QTableWidget::item {padding:3px}
QProgressBar {border:1px solid #31495a;text-align:center;border-radius:4px}
QProgressBar::chunk {background:#246b6b}
QScrollBar:vertical {background:#0d151e;width:11px;margin:0}
QScrollBar::handle:vertical {background:#405669;border-radius:4px;min-height:28px}
QScrollBar::handle:vertical:hover {background:#597489}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
QToolTip {color:#e6f1fa;background:#213343;border:1px solid #506880;padding:5px}
"""
