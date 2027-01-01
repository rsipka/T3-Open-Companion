"""Capabilities of open-firmware meters, selected by SCPI identity."""

from typing import NamedTuple


class Board(NamedTuple):
    name: str
    ble_name: str
    usb_data: bool
    deadband_ma: str
    touch: bool = True

    @property
    def screen_unlock(self):
        return (
            "Hold the left button for 2 seconds"
            if self.touch
            else "Hold Brightness (BR) for 2 seconds"
        )

    @property
    def remote_unlock(self):
        return (
            "Hold the screen for 3 seconds"
            if self.touch
            else "Hold Function (FN) for 3 seconds"
        )

    @property
    def marker(self):
        return f"ATORCH,{self.name},".encode("ascii")


T3_BOARD = Board("T3", "T3_MTR", True, "1.00")
XT369P = Board("XT369P", "XT_MTR", False, "2.00")
B50 = Board("B50", "B50_MTR", False, "1.00", touch=False)
BOARDS = {board.name: board for board in (T3_BOARD, XT369P, B50)}


def identify_model(idn):
    match idn.split(","):
        case ["ATORCH", name, serial, version] if (
            name in BOARDS and serial.strip() and version.strip()
        ):
            return BOARDS[name]
    raise ValueError(f"Expected ATORCH T3, XT369P or B50, received {idn!r}")
