"""T3 open firmware v0.6.1 profile."""

import csv
import math
import re
from typing import NamedTuple

from .measurements import FIELDS
from .settings import SETTINGS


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
    extra: dict | None = None

    def reading(self, key):
        if key in self._fields:
            return getattr(self, key)
        return self.extra.get(key) if self.extra else None

    def csv_values(self):
        data = self.extra or {}
        return (*self[:-1], *(data.get(k) for k in FIELDS))


CSV_FIELDS = (*Sample._fields[:-1], *FIELDS)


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
        spec = SETTINGS[key]
        if value is not None and not spec.accepts(value):
            raise ValueError("Invalid instrument setting")
        reply = await self.query(key + "?", write=f"{key} {value}" if value else None)
        current = reply.split(",")[0] if key == "DISP:ROT" else reply
        if not spec.accepts(current) or (value and current != value):
            raise ValueError(f"{key} readback failed ({reply!r})")
        return current

    async def files(self):
        return catalog(await self.query('MMEM:CAT? "/log"'))

    async def _check_stable(self, name, size):
        # Rotation can replace .old even though the writer targets .bin or .csv.
        status = await self.query("DATA:LOG:STAT?")
        fields = {}
        for part in status.split(","):
            key, separator, value = part.partition("=")
            if not separator or key in fields:
                raise ValueError("Cannot verify device logger status.")
            fields[key] = value
        flags = {
            "meas.bin": ("ACTIVE",),
            "meas.old": ("ACTIVE",),
            "events.csv": ("EVENTS",),
            "events.old": ("EVENTS",),
        }
        for flag in flags.get(name, ("ACTIVE", "EVENTS")):
            if fields.get(flag) != "0":
                raise ValueError(
                    f"Cannot confirm {name} is stable. Check the meter's {flag} flag."
                )
        if (await self.files()).get(name) != size:
            raise ValueError("File changed. Refresh the list.")

    async def _chunk(self, name, offset, size):
        count = min(96, size - offset)
        # Even an empty file needs a real EOF response. Zero-length requests are invalid.
        reply = await self.query(
            f'MMEM:DATA:HEX? "/log/{name}",{offset},{max(1, count)}'
        )
        n, eof, raw = reply.split(",")
        if (
            n != str(count)
            or len(raw) != 2 * count
            or not re.fullmatch("[0-9A-Fa-f]*", raw)
        ):
            raise ValueError("Incomplete log chunk")
        if eof != str(int(offset + count == size)):
            raise ValueError(
                "Unexpected EOF flag. Log grew or rotated during transfer."
            )
        return bytes.fromhex(raw)

    async def download(self, name, size, progress):
        await self._check_stable(name, size)
        data = bytearray()
        offsets = range(0, max(1, size), 96)
        for offset in offsets:
            data.extend(await self._chunk(name, offset, size))
            progress(len(data))
        # SCPI provides neither a generation number nor an open file handle.
        # Compare the entire recording, including changes away from its ends.
        await self._check_stable(name, size)
        for offset in reversed(offsets):
            if await self._chunk(name, offset, size) != data[offset : offset + 96]:
                raise ValueError("Recording changed during download. Refresh the list.")
            progress(2 * size - offset)
        await self._check_stable(name, size)
        return data
