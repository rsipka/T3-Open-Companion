"""Capabilities of open-firmware meters, selected by SCPI identity."""

from typing import NamedTuple


class Board(NamedTuple):
    name: str
    ble_name: str
    usb_data: bool
    deadband_ma: str

    @property
    def marker(self):
        return f"ATORCH,{self.name},".encode("ascii")


T3_BOARD = Board("T3", "T3_MTR", True, "1.00")
XT369P = Board("XT369P", "XT_MTR", False, "2.00")
BOARDS = {board.name: board for board in (T3_BOARD, XT369P)}


def identify_model(idn):
    match idn.split(","):
        case ["ATORCH", name, serial, version] if (
            name in BOARDS and serial.strip() and version.strip()
        ):
            return BOARDS[name]
    raise ValueError(f"Expected ATORCH T3 or XT369P, received {idn!r}")
