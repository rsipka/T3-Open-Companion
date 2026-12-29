"""T3 open firmware v0.6.1 profile."""

import csv
import math
import re
from typing import NamedTuple

SETTINGS = {
    "DISP:HOME": ("HERO", "MINMAX"),
    "DISP:ROT": ("AUTO", "0", "90", "180", "270"),
    "SENS:AVER:COUN": ("1", "4", "16", "64", "128"),
    "SENS:SAMP:RATE": (
        "10",
        "20",
        "25",
        "50",
        "100",
        "125",
        "200",
        "250",
        "333",
        "500",
    ),
}


class Sample(NamedTuple):
    volts: float
    amps: float
    watts: float
    amp_hours: float
    watt_hours: float
    dp_volts: float
    dm_volts: float
    celsius: float
    ohms: float | None


def snapshot(line):
    if not line:
        raise ValueError("No snapshot • check INA226 and NTC sensors")
    fields = list(map(float, line.split(",")))
    if len(fields) != 8 or not all(math.isfinite(x) and abs(x) < 9e37 for x in fields):
        raise ValueError("Invalid FETCh? snapshot")
    volts, amps = fields[:2]
    return Sample(*fields, abs(volts / amps) if abs(amps) >= 0.001 else None)


def catalog(line):
    used, free, *entries = next(csv.reader([line], strict=True))
    if not used.isdigit() or not free.isdigit():
        raise ValueError("Invalid memory report")
    files = {}
    for entry in entries:
        name, kind, size = entry.split(",")
        if kind == "D":
            continue
        if (
            kind != "F"
            or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name)
            or not 0 <= int(size) <= 720896
        ):
            raise ValueError("Invalid log entry")
        files[name] = int(size)
    return files


class T3:
    def __init__(self, session):
        self.session = session
        self.query = session.query

    async def identify(self):
        idn = await self.query("*IDN?")
        if not idn.startswith("ATORCH,T3,"):
            raise ValueError(f"Expected ATORCH T3, received {idn!r}")
        return idn

    async def read(self):
        return snapshot(await self.query("FETCh?"))

    async def setting(self, key, value=None):
        choices = SETTINGS[key]
        if value is not None and value not in choices:
            raise ValueError("Invalid display setting")
        reply = await self.query(key + "?", write=f"{key} {value}" if value else None)
        current = reply.split(",")[0]
        if current not in choices or (value and current != value):
            raise ValueError(f"{key} readback failed ({reply!r})")
        return current

    async def files(self):
        return catalog(await self.query('MMEM:CAT? "/log"'))

    async def download(self, name, size, progress):
        if (await self.files()).get(name) != size:
            raise ValueError("File changed. Refresh the list.")
        data = bytearray()
        while len(data) < size:
            count = min(96, size - len(data))
            reply = await self.query(
                f'MMEM:DATA:HEX? "/log/{name}",{len(data)},{count}'
            )
            n, eof, raw = reply.split(",")
            chunk = bytes.fromhex(raw)
            if int(n) != count or len(chunk) != count or eof not in ("0", "1"):
                raise ValueError("Incomplete log chunk")
            data.extend(chunk)
            if eof == "1" and len(data) != size:
                raise ValueError("File rotated during transfer")
            progress(len(data))
        return data
