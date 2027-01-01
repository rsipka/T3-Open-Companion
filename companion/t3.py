"""Shared T3, XT369P and B50 open firmware profile."""

import asyncio
import csv
import math
import re
from dataclasses import replace
from datetime import UTC, datetime
from time import monotonic
from typing import NamedTuple

from .measurements import FIELD_QUERY, FIELDS, acquire
from .models import T3_BOARD, identify_model
from .settings import DIRECTION, OPTIONAL, REMOTE, SCREEN, SETTINGS, THEME

# Firmware streams set and query forms separately, including optional path segments.
PATHS = {
    REMOTE: r"SYST(?:EM)?:LOCK(?:\[:STAT(?:E)?\]|:STAT(?:E)?)?",
    SCREEN: r"SYST(?:EM)?:LOCK:SCR(?:EEN)?",
    "SYST:LOCK:REAS": r"SYST(?:EM)?:LOCK:REAS(?:ON)?",
    THEME: r"DISP(?:LAY)?:THEM(?:E)?",
    "DISP:THEM:CAT": r"DISP(?:LAY)?:THEM(?:E)?:CAT(?:ALOG)?",
    "DISP:BRIG": r"DISP(?:LAY)?:BRIG(?:HTNESS)?",
    "TRAC:STAT": r"TRAC(?:E)?:STAT(?:US)?",
    "TRAC:DATA": r"TRAC(?:E)?:DATA",
    "DISP:FONT": r"DISP(?:LAY)?:FONT",
    "DISP:UNIT": r"DISP(?:LAY)?:UNIT(?:S)?",
    DIRECTION: r"SENS(?:E)?:CURR(?:ENT)?:REV(?:ERSE)?",
    "SYST:DIAG:MEM:PEAK": r"SYST(?:EM)?:DIAG(?:NOSTIC)?:MEM(?:ORY)?:PEAK",
    "SYST:DIAG:STAC": r"SYST(?:EM)?:DIAG(?:NOSTIC)?:STAC(?:K)?",
}
for suffix in (":AUTO", ":BOARD"):
    PATHS[DIRECTION + suffix] = PATHS[DIRECTION] + suffix


def advertised(headers):
    result = set()
    for item in headers.upper().split(","):
        item = item.strip().removeprefix(":")
        for key, pattern in PATHS.items():
            if re.fullmatch(pattern, item.removesuffix("?")):
                result.add(key + ("?" if item.endswith("?") else ""))
                break
    return result


class Sample(NamedTuple):
    volts: float | None
    amps: float | None
    watts: float | None
    amp_hours: float | None
    watt_hours: float | None
    dp_volts: float | None
    dm_volts: float | None
    celsius: float | None
    ohms: float | None
    extra: dict | None = None
    offsets: dict[str, float] | None = None
    current_polarity: str = "UNKNOWN"

    def reading(self, key):
        if key in self._fields:
            return getattr(self, key)
        return self.extra.get(key) if self.extra else None

    def offset(self, key):
        if not self.offsets or key not in FIELD_QUERY:
            return 0.0
        return self.offsets.get(FIELD_QUERY[key], 0.0)

    def csv_values(self, anchor=0.0, low=-math.inf, high=math.inf):
        # Keep the cycle anchor even when only a later sensor is in view.
        base = (
            self[: len(ELECTRICAL)]
            if low <= anchor <= high
            else (None,) * len(ELECTRICAL)
        )
        data = self.extra or {}
        times = self.offsets or {}
        offsets = [times.get(FIELD_QUERY[k]) for k in FIELDS]
        included = [low <= anchor + (dt or 0) <= high for dt in offsets]
        return (
            *base,
            *(data.get(k) if keep else None for k, keep in zip(FIELDS, included)),
            *(dt if keep else None for dt, keep in zip(offsets, included)),
            self.current_polarity if low <= anchor <= high else None,
        )


ELECTRICAL = Sample._fields[: Sample._fields.index("extra")]
CSV_FIELDS = (
    *ELECTRICAL,
    *FIELDS,
    *(f"{key}_offset_s" for key in FIELDS),
    "current_polarity",
)

POLARITY_QUERY = "SENS:CURR:REV:BOARD?"


def polarity_status(line):
    board, _, state = line.partition(",")
    if board in {"BMP280", "ENS220", "UNKNOWN"} and state in {
        "OK",
        "PENDING",
        "FALLBACK",
    }:
        return state
    return "UNKNOWN"


class Cycle(NamedTuple):
    received: float
    utc: str
    sample: Sample
    failures: list[str]


def snapshot(line, board=T3_BOARD):
    if not line:
        raise ValueError("No snapshot • check INA226 and NTC sensors")
    fields = list(map(float, line.split(",")))
    if not board.usb_data:
        if fields[5:7] != [9.91e37, 9.91e37]:
            raise ValueError("Expected unavailable D+/D− fields")
        fields[5:7] = [None, None]
    if len(fields) != 8 or not all(
        math.isfinite(x) and abs(x) < 9e37 for x in fields if x is not None
    ):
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


# First two failures retry at normal cadence. Bound the total number of
# failed requests because each can add an entry to the firmware error queue.
FETCH_DELAYS = (0, 0, 2, 4, 8, 16, 30, math.inf)


class IdentityChanged(ValueError):
    """Stop recovery before issuing any further queries to another meter."""


class T3:
    def __init__(self, session):
        self.session = session
        self.acquisition = asyncio.Lock()
        self.board = T3_BOARD
        self.has_polarity = False
        self.commands = set()
        self.lock_reason = "Unknown"
        self.themes = ()
        self.query = session.query
        self.retry_electrical()

    def retry_electrical(self):
        self.fetch_failures = 0
        self.next_fetch = 0.0

    @property
    def electrical_paused(self):
        return math.isinf(self.next_fetch)

    async def identify(self, expected=None):
        idn = await self.query("*IDN?")
        if expected is not None and idn != expected:
            raise IdentityChanged(
                f"Identity changed from {expected!r} to {idn!r}. Scan and select the meter again."
            )
        self.board = identify_model(idn)
        # Querying an unsupported header would enqueue a firmware error.
        headers = await self.query("SYST:HELP:HEADers?", timeout=12)
        self.commands = advertised(headers)
        self.has_polarity = DIRECTION + ":BOARD?" in self.commands
        self.themes = ()
        self.lock_reason = "Unknown"
        return idn

    async def read_cycle(self, groups, channels, errors):
        # Drain the entire group, including optional queries, before audio gets the link.
        async with self.acquisition:
            return await self._read_cycle(groups, channels, errors)

    async def _read_cycle(self, groups, channels, errors):
        # Only snapshot parsing failures count. A broken transport propagates.
        # When skipping FETCH, anchor independent replies to the cycle start.
        skipped = self.next_fetch > 0 and monotonic() < self.next_fetch
        if not skipped:
            before = await self.query(POLARITY_QUERY) if self.has_polarity else None
            line = await self.query("FETCh?")
        received = monotonic()
        utc = datetime.now(UTC).isoformat()
        sample = Sample(*(None,) * len(ELECTRICAL))
        if not skipped:
            try:
                sample = snapshot(line, self.board)
            except ValueError:
                delay = FETCH_DELAYS[self.fetch_failures]
                self.fetch_failures += 1
                self.next_fetch = received + delay if delay else 0.0
            else:
                self.retry_electrical()
            if self.has_polarity:
                # Compare the complete board and trust replies. The FETCH
                # receipt above stays the time anchor for all sensor offsets.
                after = await self.query(POLARITY_QUERY)
                status = polarity_status(after)
                if "UNKNOWN" in (polarity_status(before), status):
                    status = "UNKNOWN"
                elif before != after:
                    status = "UNCERTAIN"
                sample = sample._replace(current_polarity=status)
        offsets = {}

        async def timed_query(cmd):
            reply = await self.query(cmd)
            offsets[cmd] = monotonic() - received
            return reply

        data, failures = await acquire(timed_query, groups, channels, errors)
        if sample.volts is None:
            status = "Electrical snapshot"
            if self.electrical_paused:
                status += " paused • use Retry unavailable"
            elif self.next_fetch:
                status += " • retry scheduled"
            failures.insert(0, status)
        return Cycle(
            received, utc, sample._replace(extra=data, offsets=offsets), failures
        )

    def choices(self, key):
        if key == THEME:
            return self.themes
        choices = SETTINGS[key].choices
        if key == "DISP:HOME" and "DISP:UNIT?" in self.commands:
            return choices + ("BIG",)
        return choices

    @property
    def has_trace(self):
        return {"TRAC:STAT?", "TRAC:DATA?"} <= self.commands

    async def trace_window(self, start):
        """One firmware reply only. The raw ring has no stable sample IDs."""
        if not self.has_trace or not isinstance(start, int) or not 0 <= start < 5000:
            raise ValueError("Unsupported trace or invalid start index")
        status = await self.query("TRAC:STAT?")
        if not re.fullmatch(r"[0-9]+(?:,[0-9]+){3}", status):
            raise ValueError("Invalid trace status")
        count, capacity, rate, span = map(int, status.split(","))
        if not 0 <= count <= capacity <= 5000 or capacity == 0:
            raise ValueError("Invalid trace capacity")
        if start >= count:
            raise ValueError(
                f"Trace contains {count} samples. Choose a lower index or wait for samples."
            )
        header, *pairs = (await self.query(f"TRAC:DATA? {start},12")).split(";")
        if not re.fullmatch(r"[0-9]+,[0-9]+", header):
            raise ValueError("Invalid trace header")
        size, total = map(int, header.split(","))
        if not (1 <= size == len(pairs) <= 12 and start + size <= total <= capacity):
            raise ValueError("Incomplete trace or buffer reset. Read again.")
        rows = []
        for index, pair in enumerate(pairs, start):
            if not re.fullmatch(r"-?[0-9]{1,10},-?[0-9]{1,10}", pair):
                raise ValueError("Invalid voltage/current trace pair")
            mv, ma = map(int, pair.split(","))
            rows.append((index, mv, ma))
        return count, capacity, rate, span, rows

    async def diagnostics(self):
        details = {}
        for key, label in (
            ("SYST:DIAG:MEM:PEAK?", "Heap since boot · B"),
            ("SYST:DIAG:STAC?", "Stacks · B (used/free/size/saturated)"),
        ):
            if key in self.commands:
                details[label] = (await self.query(key)).replace(",", ", ")
        return details

    async def locks(self):
        self.lock_reason = "Unknown"
        reason = await self.query("SYST:LOCK:REAS?")
        if reason != "NONE" and not set(reason.split(",")) <= {
            "LOCAL",
            "REMOTE",
            "I2C_STRESS",
            "AUD_CAP",
            "AUD_BENCH",
        }:
            raise ValueError("Unknown lock reason")
        self.lock_reason = reason
        return reason.split(",")

    async def lock_setting(self, key, value):
        # LOCK? includes busy and local locks. Only REAS? identifies REMOTE.
        flag = "LOCAL" if key == SCREEN else "REMOTE"
        if value == "1" and await self.locks() != ["NONE"]:
            raise ValueError(f"Release the active lock first ({self.lock_reason}).")
        reply = await self.query(key + "?", write=f"{key} {value}" if value else None)
        reasons = await self.locks()
        state = str(int(flag in reasons))
        effective = str(int(reasons != ["NONE"])) if key == REMOTE else state
        if reply != effective or (value is not None and value != state):
            raise ValueError("Lock state changed. Read locks again.")
        return state

    @staticmethod
    def setting_command(key, value):
        if value is None:
            return None
        if key == DIRECTION:
            return {
                "AUTO": DIRECTION + ":AUTO 1",
                "NORMAL": DIRECTION + " 0",
                "REVERSED": DIRECTION + " 1",
            }[value]
        return f"{key} {value}"

    async def direction(self, value):
        # Writing REV ends AUTO even when the effective sign is unchanged.
        command = self.setting_command(DIRECTION, value)
        auto = await self.query(DIRECTION + ":AUTO?", write=command)
        reverse = await self.query(DIRECTION + "?")
        if auto not in ("0", "1") or reverse not in ("0", "1"):
            raise ValueError("Invalid polarity reply")
        mode = "AUTO" if auto == "1" else ("REVERSED" if reverse == "1" else "NORMAL")
        if value and mode != value:
            raise ValueError("Direction readback failed")
        return mode

    async def setting(self, key, value=None):
        if any(key in group for group in OPTIONAL.values()):
            required = {key, key + "?"}
            if key in (REMOTE, SCREEN):
                required.add("SYST:LOCK:REAS?")
            if key == DIRECTION:
                required.update({key + ":AUTO", key + ":AUTO?"})
            if key == THEME:
                required.add("DISP:THEM:CAT?")
            if not required <= self.commands:
                raise ValueError("Not advertised by this firmware")
        if key == THEME:
            self.themes = ()
            names = tuple((await self.query("DISP:THEM:CAT?")).split(","))
            if not all(
                re.fullmatch("[A-Z][A-Z0-9_]{0,23}", name) for name in names
            ) or len(set(names)) != len(names):
                raise ValueError("Invalid theme catalogue")
            self.themes = names
        spec = SETTINGS[key]
        if key in (THEME, "DISP:HOME"):
            spec = replace(spec, choices=self.choices(key))
        if value is not None and not spec.accepts(value):
            raise ValueError("Invalid instrument setting")
        if key == DIRECTION:
            return await self.direction(value)
        if key in (REMOTE, SCREEN):
            return await self.lock_setting(key, value)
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
