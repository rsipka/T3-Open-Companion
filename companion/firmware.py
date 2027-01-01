"""T3O1 package checks and explicit, non-retrying OTA transactions."""

import base64
import binascii
import hashlib
import lzma
import struct
import zlib
from typing import NamedTuple

from .management import fields, logger_status
from .models import BOARDS, identify_model

CHUNK_BYTES = 162
WINDOW_LINES = 3
STATUS = "SYST:OTA:STAT?"
MAX_SIZE = 720896 - 16384


class Image(NamedTuple):
    raw: bytes
    length: int
    crc: int
    dcrc: int
    model: str

    @property
    def digest(self):
        return hashlib.sha256(self.raw).hexdigest()

    @property
    def identity(self):
        return (len(self.raw), len(self.raw), zlib.crc32(self.raw))


def supported_lzma(body, length):
    """Limits of the decoder on the meter (t3_ota.c), checked on the 13-byte LZMA header."""
    if len(body) < 13:
        return False
    props, dictionary, declared = struct.unpack_from("<BIQ", body)
    if declared not in (length, 0xFFFFFFFFFFFFFFFF):
        return False
    if props >= 9 * 5 * 5:
        return False
    lc, lp, pb = props % 9, props // 9 % 5, props // 45
    # t3_ota.c treats a zero dictionary field as one byte.
    return lc + lp <= 3 and pb <= 4 and max(dictionary, 1) <= 32768


def inspect_image(raw):
    if not 77 < len(raw) <= MAX_SIZE:
        raise ValueError("Invalid OTA package length")
    (
        magic,
        version,
        codec,
        flags,
        n,
        length,
        packed_crc,
        crc,
        dcrc,
        reserved,
        chip,
        pad,
        header_crc,
    ) = struct.unpack_from("<4sHHIIIIIHH8s20sI", raw)
    body = raw[64:]
    if (
        (magic, version, codec, flags, chip, reserved, pad)
        != (b"T3O1", 1, 2, 0, b"AC707N\0\0", 0, bytes(20))
        or length % 32
        or not 0 < length <= 0x12A000 - 0x5100
        or n != len(body)
        or header_crc != zlib.crc32(raw[:60])
        or zlib.crc32(body) != packed_crc
        or not supported_lzma(body, length)
    ):
        raise ValueError(
            "Expected a valid T3O1 AC707N package. Raw app and slot binaries cannot be installed directly."
        )
    unpack = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=2**20)
    app = unpack.decompress(body, max_length=length + 1)
    if (
        not unpack.eof
        or unpack.unused_data
        or len(app) != length
        or zlib.crc32(app) != crc
        or binascii.crc_hqx(app, 0) != dcrc
    ):
        raise ValueError("Firmware payload failed length or checksum verification")
    # All supported boards use AC707N. Inspect the decompressed IDN format string,
    # and count legacy BLE markers as evidence of a conflicting target.
    targets = [
        b
        for b in BOARDS.values()
        if b.marker in app or f"\0{b.name}_BLE\0".encode("ascii") in app
    ]
    if len(targets) != 1 or targets[0].marker not in app:
        raise ValueError(
            "Unknown or ambiguous firmware target. Select an open firmware package for one board."
        )
    return Image(raw, length, crc, dcrc, targets[0].name)


def check_model(idn, image):
    board = identify_model(idn)
    if board.name != image.model:
        raise ValueError(f"{image.model} firmware cannot be used on {board.name}.")


def load(path):
    with path.open("rb") as file:
        return inspect_image(file.read(MAX_SIZE + 1))


def numbers(line, count):
    parts = line.split(",")
    if len(parts) != count:
        raise ValueError("Invalid OTA reply")
    return tuple(int(v, 16 if v.lower().startswith("0x") else 10) for v in parts)


async def preflight(query, image):
    check_model(await query("*IDN?"), image)
    if await query("SYST:DIAG?") != "0":
        raise ValueError("Disable diagnostic unlock. Use local OTA ARM only.")
    logger = await logger_status(query)
    if (
        logger.active
        or logger.events
        or not (await query("AUD:CAP:STAT?")).startswith("IDLE,")
    ):
        raise ValueError("Stop audio, logging and event mirroring before OTA.")


async def stage(query, image, progress, cancel, *, conservative=False):
    await preflight(query, image)
    mem = fields(await query("MMEM:STAT?"))
    if (
        mem.get("MOUNTED") != "1"
        or int(mem["FREE_B"]) // 4096 * 4000 < len(image.raw) + 16384
    ):
        raise ValueError("Insufficient flash space. No logs will be cleared.")
    if numbers(await query(STATUS), 6)[:2] != (0, 1):
        raise ValueError("Require IDLE and local OTA ARM before staging.")
    total = len(image.raw)
    pos = "SYST:OTA:POS?"
    if cancel.is_set():
        raise ValueError("Staging cancelled")
    begin = f"SYST:OTA:BEG {total},0x{zlib.crc32(image.raw):08X},0"
    if numbers(await query(pos, write=begin), 5) != (1, 0, total, 0, 0):
        raise ValueError("Staging not confirmed")
    crc = 0
    window = 1 if conservative else WINDOW_LINES
    for offset in range(0, total, window * CHUNK_BYTES):
        if cancel.is_set():
            raise ValueError(
                "Upload stopped. Use Discard stage to remove the partial package."
            )
        end = min(offset + window * CHUNK_BYTES, total)
        commands = []
        for start in range(offset, end, CHUNK_BYTES):
            chunk = image.raw[start : start + CHUNK_BYTES]
            commands.append(
                f'SYST:OTA:DATA {start},"{base64.b64encode(chunk).decode()}"'
            )
            crc = zlib.crc32(chunk, crc)
        # Keep the legacy single setter path for conservative transfers.
        writes = commands[0] if conservative else tuple(commands)
        if numbers(await query(pos, write=writes), 5) != (1, end, total, crc, 0):
            raise ValueError(
                f"Staging mismatch after {offset:,} confirmed bytes. Check status before continuing."
            )
        progress(end, total)


async def verify(query, image):
    check_model(await query("*IDN?"), image)
    state, _, written, total, crc, _ = numbers(await query(STATUS), 6)
    if state not in (1, 2) or (written, total, crc) != image.identity:
        raise ValueError("The stage does not match the selected file.")
    result = (await query("SYST:OTA:VER?", timeout=120)).split(",", 5)
    if (
        len(result) != 6
        or numbers(",".join(result[:4]), 4) != (1, image.length, image.crc, image.dcrc)
        or not 1 <= int(result[4]) <= 184
    ):
        raise ValueError("Device verification failed. " + result[-1])
    state, armed, *rest = numbers(await query(STATUS), 6)
    if (state, *rest) != (2, *image.identity, 1):
        raise ValueError("Device did not confirm the verified image.")
    return armed


async def install(session, image):
    await preflight(session.query, image)
    if await verify(session.query, image) != 1:
        raise ValueError("Re-arm OTA on the meter first.")

    def check(line):
        if numbers(line, 6) != (2, 1, *image.identity, 1):
            raise ValueError("OTA state changed. Installation cancelled.")

    await session.final_write(
        STATUS, check, "SYST:OTA:COMM", lambda idn: check_model(idn, image)
    )
