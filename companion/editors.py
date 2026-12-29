"""Editors convert to and from the T3's canonical ASCII values."""

from PySide6 import QtWidgets as W

from .settings import PAIR, SWITCH, TIMES


class ConversionTimes(W.QWidget):
    def __init__(self):
        super().__init__()
        row = W.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.fields = []
        for title in ("Bus", "Shunt"):
            field = W.QComboBox()
            field.addItems(TIMES)
            field.setAccessibleName(title)
            self.fields.append(field)
            row.addWidget(field)

    def setCurrentIndex(self, index):
        for field in self.fields:
            field.setCurrentIndex(index)

    def setCurrentText(self, value):
        for field, t in zip(self.fields, value.split(","), strict=True):
            field.setCurrentText(t)

    def currentText(self):
        return ",".join(field.currentText() for field in self.fields)


class Numeric(W.QDoubleSpinBox):
    def setCurrentIndex(self, index):
        if index == -1:
            self.clear()

    def setCurrentText(self, text):
        self.setValue(float(text))
        self.lineEdit().setText(self.textFromValue(self.value()))

    def currentText(self):
        self.interpretText()
        return f"{self.value():.{self.decimals()}f}"


def editor(key, spec):
    if key == PAIR:
        return ConversionTimes()
    if spec.limits:
        field = Numeric()
        field.setDecimals(spec.decimals)
        field.setRange(*spec.limits)
        field.setSingleStep(10**-spec.decimals)
        return field
    field = W.QComboBox()
    field.addItems(spec.choices)
    if spec.choices == SWITCH:
        field.setItemText(0, "0 · Off")
        field.setItemText(1, "1 · On")
    return field
