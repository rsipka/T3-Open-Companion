"""T3 device management and saved recording formats, firmware v0.6.1."""

import csv
import io
import os
import re
import struct
import time
import zipfile
from pathlib import Path
from typing import NamedTuple

from .measurements import timestamp
from .storage import publish

LOG_FILES = {"meas.bin", "meas.old", "events.csv", "events.old"}
RECORD = struct.Struct("<QiiIhBB")


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (7 if crc & 128 else 0)) & 255
    return crc


def recording_csv(data):
    if len(data) % RECORD.size:
        raise ValueError(
            "Incomplete 24-byte record. Download the original for inspection."
        )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "ts_ms",
            "synced",
            "volts",
            "amps",
            "watts",
            "celsius",
            "flags",
            "current_polarity",
        )
    )
    for offset in range(0, len(data), RECORD.size):
        ms, uv, ua, uw, temp, flags, checksum = RECORD.unpack_from(data, offset)
        if crc8(data[offset : offset + 23]) != checksum:
            raise ValueError(f"CRC mismatch at record {offset // 24}. CSV not saved.")
        values = [f"{v / 1e6:.6f}" for v in (uv, ua, uw)] if flags & 2 else [""] * 3
        writer.writerow(
            (
                ms,
                flags & 1,
                *values,
                f"{temp / 10:.1f}" if flags & 4 else "",
                flags,
                "FALLBACK" if flags & 8 else "UNKNOWN",
            )
        )
    return output.getvalue().encode("utf8")


def fields(line):
    result = {}
    for part in line.split(","):
        key, sep, val = part.partition("=")
        if not sep or not val or key in result:
            raise ValueError("Invalid device status")
        result[key] = val
    return result


class Logger(NamedTuple):
    active: bool
    interval: int
    mode: str
    records: int
    size: int
    drops: int
    events: bool

    @classmethod
    def parse(cls, line):
        items = fields(line)
        if (
            items.get("ACTIVE") not in {"0", "1"}
            or items.get("EVENTS") not in {"0", "1"}
            or items.get("MODE") not in {"STOP", "CIRC"}
            or not all(
                items.get(k, "").isdigit() for k in ("INT_MS", "RECS", "BYTES", "DROPS")
            )
        ):
            raise ValueError("Cannot verify logger status")
        return cls(
            items["ACTIVE"] == "1",
            int(items["INT_MS"]),
            items["MODE"],
            int(items["RECS"]),
            int(items["BYTES"]),
            int(items["DROPS"]),
            items["EVENTS"] == "1",
        )


def event_counts(line):
    queued, drops = line.split(",")
    if not queued.isdigit() or not drops.isdigit():
        raise ValueError("Invalid event counters")
    return int(queued), int(drops)


def parse_event(line):
    if line == "EMPTY":
        return None
    ms, sync, severity, source, tag, a, b = line.split(",")
    if (
        not ms.isdigit()
        or sync not in ("0", "1")
        or severity not in tuple("01234567")
        or not all(re.fullmatch(r"[A-Za-z0-9_]+", s) for s in (source, tag))
    ):
        raise ValueError("Invalid event")
    return (int(ms), int(sync), int(severity), source, tag, int(a), int(b))


def epoch_ms(line):
    if not re.fullmatch(r"[0-9]+\.[0-9]{3}", line):
        raise ValueError("Invalid clock response")
    return int(line.replace(".", ""))


async def sync_clock(query):
    # Compute UTC after gaining the session lock, so queued queries add no skew.
    def command():
        now = time.time_ns() // 1_000_000
        if not 946684800000 <= now <= 4102444799999:
            raise ValueError("PC clock outside the T3 date range")
        return f"SYST:TIME:EPOCH {now // 1000}.{now % 1000:03}"

    actual = epoch_ms(await query("SYST:TIME:EPOCH?", write=command))
    if (
        abs(actual - time.time_ns() // 1_000_000) > 2000
        or await query("SYST:TIME:SYNC?") != "1"
    ):
        raise ValueError(
            "Clock sync could not be verified within 2 seconds. Refresh device info."
        )
    return actual


async def device_info(query):
    info = {}
    for name, cmd in (
        ("Identity", "*IDN?"),
        ("Firmware build", "SYST:INFO:BUILD?"),
        ("Firmware source", "SYST:INFO:URL?"),
        ("Bluetooth", "SYST:COMM:BLE:STATE?"),
        ("Uptime (s)", "SYST:UPT?"),
    ):
        info[name] = await query(cmd) or "Unavailable"
    epoch = epoch_ms(await query("SYST:TIME:EPOCH?"))
    info["Clock (UTC)"] = timestamp(epoch, 1) if epoch else "Unsynchronized"
    if epoch:
        info["Device minus PC"] = (
            f"{epoch - time.time_ns() // 1_000_000:+,} ms at receipt"
        )
    memory = fields(await query("MMEM:STAT?"))
    info["Flash storage"] = (
        f"{int(memory['FREE_B']):,} of {int(memory['TOTAL_B']):,} bytes free"
        if memory.get("MOUNTED") == "1"
        else "Not mounted"
    )
    queued, drops = event_counts(await query("SYST:LOG:COUN?"))
    info["Event queue"] = f"{queued} pending   ·   {drops} dropped"
    return info


async def logger_status(query):
    return Logger.parse(await query("DATA:LOG:STAT?"))


async def set_logging(query, active, expected=None):
    current = await logger_status(query)
    if expected and (current.mode, current.interval) != (
        expected.mode,
        expected.interval,
    ):
        raise ValueError("Logger settings changed. Review them and try again.")
    if current.active == active:
        return current
    action = "START" if active else "STOP"
    result = Logger.parse(await query("DATA:LOG:STAT?", write="DATA:LOG:" + action))
    if result.active != active:
        raise ValueError(f"Logger {action} was not verified. Refresh status.")
    return result


class Backup(NamedTuple):
    path: Path
    files: dict[str, bytes]
    status: Logger
    published: os.stat_result

    def verify(self):
        current = self.path.stat()
        if (
            not os.path.samestat(self.published, current)
            or current.st_ctime_ns != self.published.st_ctime_ns
            or current.st_mtime_ns != self.published.st_mtime_ns
            or self.path.is_symlink()
        ):
            raise ValueError("The published backup was replaced. Erase cancelled.")
        with zipfile.ZipFile(self.path) as archive:
            if archive.namelist() != list(self.files) or any(
                archive.read(name) != data for name, data in self.files.items()
            ):
                raise ValueError("Backup differs from the verified recordings.")


async def inventory(meter):
    files = await meter.files()
    status = await logger_status(meter.query)
    if status.active or status.events:
        raise ValueError(
            "Stop measurement logging and disable event mirroring before erasing."
        )
    if not files:
        raise ValueError("No saved logs found.")
    if files.keys() - LOG_FILES or status.size != files.get("meas.bin", 0):
        raise ValueError("Cannot verify the complete device log list.")
    return files, status


async def read_logs(meter, sizes, progress):
    result = {}
    total = sum(sizes.values()) * 2
    done = 0
    for name, size in sizes.items():
        data = await meter.download(
            name, size, lambda n, base=done: progress(base + n, total)
        )
        if len(data) != size:
            raise ValueError("Incomplete recording.")
        result[name] = bytes(data)
        done += 2 * size
    return result


async def backup_logs(meter, path, progress):
    sizes, status = await inventory(meter)
    data = await read_logs(meter, sizes, progress)
    if await inventory(meter) != (sizes, status):
        raise ValueError("Device logs changed during backup.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, raw in data.items():
            archive.writestr(name, raw)
    try:
        publish(path, output.getvalue(), durable=True)
    except OSError as exc:
        raise OSError(
            f"Cannot confirm durable backup storage. Erase cancelled. "
            f"A ZIP may remain at {path}. {exc}"
        ) from exc
    backup = Backup(path, data, status, path.stat())
    backup.verify()
    return backup


async def clear_logs(meter, backup, progress):
    sizes = {name: len(data) for name, data in backup.files.items()}
    expected = (sizes, backup.status)
    if await inventory(meter) != expected:
        raise ValueError("Log list or logger status changed. Review the files again.")
    if await read_logs(meter, sizes, progress) != backup.files:
        raise ValueError("Log content changed since backup. Erase cancelled.")
    if await meter.files() != sizes:
        raise ValueError("Log list changed. Erase cancelled.")
    backup.verify()

    def check(line):
        if Logger.parse(line) != backup.status:
            raise ValueError("Logger status changed. Erase cancelled.")

    # v0.6.1 has no conditional CLEAR. The lock only excludes our own traffic.
    result = Logger.parse(
        await meter.session.guarded_write("DATA:LOG:STAT?", "DATA:LOG:CLEAR", check)
    )
    if (
        result.active
        or result.events
        or result.size
        or LOG_FILES.intersection(await meter.files())
    ):
        raise ValueError("Could not verify erasure. Refresh the file list.")
    return result
