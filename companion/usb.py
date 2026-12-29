"""Experimental host transport for USB CDC firmware or an external SCPI bridge."""

import asyncio
import os
from typing import NamedTuple

import serial
from serial.tools import list_ports

# These are HID or loader identities. None speaks serial SCPI.
MAINTENANCE = {(0x0483, 0x5750), (0x0483, 0x5B50), (0x4C4A, 0x2942)}


class Port(NamedTuple):
    device: str
    vid: int
    pid: int
    serial_number: str | None
    location: str | None


def candidates():
    result = []
    for item in list_ports.comports():
        ids = item.vid, item.pid
        if None in ids or ids in MAINTENANCE:
            continue
        port = Port(item.device, *ids, item.serial_number, item.location)
        result.append(
            (
                f"{item.device} · {item.vid:04X}:{item.pid:04X} · {item.description}",
                port,
            )
        )
    return result


class UsbSerial:
    def __init__(self, selection):
        self.selection = selection
        self.reader = asyncio.StreamReader()
        self.port = self.pump = None
        self.received = 0

    def _open(self):
        if not any(port == self.selection for _, port in candidates()):
            raise ValueError("USB selection changed. Scan again.")
        port = serial.Serial(
            baudrate=115200,
            timeout=0,
            write_timeout=1,
            exclusive=True if os.name == "posix" else None,
        )
        port.port = self.selection.device
        port.dtr = port.rts = False
        port.open()
        return port

    async def open(self):
        opening = asyncio.create_task(asyncio.to_thread(self._open))
        try:
            self.port = await asyncio.shield(opening)
        except asyncio.CancelledError:

            def cleanup(task):
                if not task.cancelled() and task.exception() is None:
                    task.result().close()

            opening.add_done_callback(cleanup)
            raise
        self.pump = asyncio.create_task(self._receive())

    async def _receive(self):
        try:
            while True:
                data = self.port.read(4096)
                if data:
                    self.received += len(data)
                    if self.received > 4096:
                        raise ValueError("Too much unsolicited serial data")
                    self.reader.feed_data(data)
                await asyncio.sleep(0.01)
        except (OSError, ValueError) as exc:
            self.reader.set_exception(ConnectionError(f"USB disconnected. {exc}"))

    async def send(self, data):
        if self.reader.exception():
            raise self.reader.exception()
        self.received = 0
        if await asyncio.to_thread(self.port.write, data) != len(data):
            raise ConnectionError("Incomplete serial write")

    async def close(self):
        if self.pump:
            self.pump.cancel()
            await asyncio.gather(self.pump, return_exceptions=True)
        if self.port:
            self.port.close()
        self.reader.feed_eof()
