"""T3A1 mono audio over the dedicated BLE notify characteristic."""

import asyncio
import binascii
import io
import struct
import wave
from contextlib import suppress

from .management import logger_status
from .settings import SETTINGS

AUDIO = "6e400005-b5a3-f393-e0a9-e50e24dcca9e"
STATUS = "AUD:CAP:STAT?"
STEPS = tuple(
    map(
        int,
        [
            "7",
            "8",
            "9",
            "10",
            "11",
            "12",
            "13",
            "14",
            "16",
            "17",
            "19",
            "21",
            "23",
            "25",
            "28",
            "31",
            "34",
            "37",
            "41",
            "45",
            "50",
            "55",
            "60",
            "66",
            "73",
            "80",
            "88",
            "97",
            "107",
            "118",
            "130",
            "143",
            "157",
            "173",
            "190",
            "209",
            "230",
            "253",
            "279",
            "307",
            "337",
            "371",
            "408",
            "449",
            "494",
            "544",
            "598",
            "658",
            "724",
            "796",
            "876",
            "963",
            "1060",
            "1166",
            "1282",
            "1411",
            "1552",
            "1707",
            "1878",
            "2066",
            "2272",
            "2499",
            "2749",
            "3024",
            "3327",
            "3660",
            "4026",
            "4428",
            "4871",
            "5358",
            "5894",
            "6484",
            "7132",
            "7845",
            "8630",
            "9493",
            "10442",
            "11487",
            "12635",
            "13899",
            "15289",
            "16818",
            "18500",
            "20350",
            "22385",
            "24623",
            "27086",
            "29794",
            "32767",
        ],
    )
)


def decode(block):
    if len(block) < 4 or block[2] > 88:
        raise ValueError("Invalid IMA block")
    value, index = struct.unpack_from("<hB", block)
    samples = [value]
    for byte in block[4:]:
        for code in (byte & 15, byte >> 4):
            step = STEPS[index]
            delta = (step >> 3) + sum(
                step >> shift for shift in range(3) if code & (4 >> shift)
            )
            value = max(
                -32768, min(32767, value - delta if code & 8 else value + delta)
            )
            index = max(0, min(88, index + (-1, -1, -1, -1, 2, 4, 6, 8)[code & 7]))
            samples.append(value)
    return struct.pack(f"<{len(samples)}h", *samples)


class Recording:
    def __init__(self, rate, codec):
        self.rate = rate
        self.adpcm = codec == "ADPCM"
        self.pcm = bytearray()
        self.session = None
        self.seq = 0

    def feed(self, packet):
        if not 14 <= len(packet) <= 238:
            raise ValueError("Invalid audio packet size")
        magic, seq, sid, flags, rate, size, crc = struct.unpack_from(
            "<4sHBBHHH", packet
        )
        body = packet[14:]
        if (
            magic != b"T3A1"
            or size != len(body)
            or binascii.crc_hqx(packet[:12] + body, 65535) != crc
        ):
            raise ValueError("Invalid audio packet or CRC")
        if self.session is None:
            self.session = sid
        if (
            flags & 0x7C
            or sid != self.session
            or seq != self.seq
            or rate != self.rate
            or bool(flags & 128) != self.adpcm
            or bool(flags & 1) != (self.seq == 0)
        ):
            raise ValueError("Aborted, dropped or out-of-order audio")
        self.seq += 1
        if flags & 2:
            count = int.from_bytes(body, "little")
            if (
                size != 4
                or not count
                or len(self.pcm) - 2 * count not in ((0, 2) if self.adpcm else (0,))
            ):
                raise ValueError("Incomplete audio capture")
            del self.pcm[2 * count :]
            return True
        if not size or (not self.adpcm and size % 2):
            raise ValueError("Invalid audio samples")
        self.pcm.extend(decode(body) if self.adpcm else body)
        if len(self.pcm) > 2 * (rate * 300 + 441):
            raise ValueError("Audio duration exceeded")
        return False

    def wav(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as file:
            file.setparams((1, 2, self.rate, 0, "NONE", ""))
            file.writeframes(self.pcm)
        return buffer.getvalue()


def check_size(rate, codec, ms, mode):
    if (
        str(rate) not in SETTINGS["SENS:MIC:SRAT"].choices
        or codec not in ("PCM16", "ADPCM")
        or not 500 <= ms <= 15000
    ):
        raise ValueError("Invalid capture parameters")
    if mode == "STREAM":
        if codec != "ADPCM" or rate > 24000:
            raise ValueError("Streaming requires ADPCM at 24 kHz or below.")
        return
    n = (rate * ms + 999) // 1000
    full, last = divmod(n, 441)
    size = 2 * n if codec == "PCM16" else full * 224 + (4 + last // 2 if last else 0)
    if mode != "ONESHOT" or size > 53248:
        raise ValueError(
            "Capture exceeds 53,248 bytes. Shorten it or lower the microphone rate."
        )


async def check_logger(query):
    if (await logger_status(query)).active:
        raise ValueError(
            "Device logging is active. Audio can lose logged samples. Stop logging on the Device tab before recording."
        )


async def ready(query):
    await check_logger(query)
    state = (await query(STATUS)).split(",")
    if (
        len(state) != 10
        or state[0] != "IDLE"
        or state[4] != "1"
        or await query("SENS:MIC:STATE?") != "1"
    ):
        raise ValueError(
            "Enable the microphone under Instrument, arm REC on the meter and wait for IDLE."
        )
    return int(await query("SENS:MIC:SRAT?"))


async def record(meter, rate, codec, ms, mode, stop, progress, on_pause=None):
    # SCPI replies take priority over audio notifications on the BLE link.
    async with meter.acquisition:
        if stop.is_set():
            raise ValueError("Capture cancelled")
        if on_pause:
            on_pause()
        return await _record(meter, rate, codec, ms, mode, stop, progress)


async def _record(meter, rate, codec, ms, mode, stop, progress):
    query = meter.query
    link = meter.session.link
    client = getattr(link, "client", None)
    if not client or not hasattr(client, "start_notify"):
        raise ValueError("WAV capture requires direct BLE or Simulator.")
    if await ready(query) != rate:
        raise ValueError("Microphone rate changed")
    check_size(rate, codec, ms, mode)
    settings = [("MODE", mode), ("FORM", codec)]
    if mode == "ONESHOT":
        settings.append(("DUR", str(ms)))
    for key, value in settings:
        if stop.is_set():
            raise ValueError("Capture cancelled")
        cmd = "AUD:CAP:" + key
        if await query(cmd + "?", write=cmd + " " + value) != value:
            raise ValueError("Could not verify " + cmd)
    audio = Recording(rate, codec)
    done = asyncio.get_running_loop().create_future()

    def notify(_, data):
        if done.done():
            return
        try:
            if audio.feed(bytes(data)):
                done.set_result(None)
            elif audio.seq % 20 == 1:
                progress(f"Received {len(audio.pcm) / 2 / rate:.2f} s")
        except ValueError as exc:
            done.set_result(exc)

    def confirm_start(line):
        state = line.split(",")
        if stop.is_set():
            raise ValueError("Capture cancelled")
        if (
            audio.session is not None
            or done.done()
            or len(state) != 10
            or state[:5] != ["IDLE", mode, codec, str(rate), "1"]
        ):
            raise ValueError(
                "Capture state changed before START. Review settings and REC ARM."
            )

    await client.start_notify(AUDIO, notify)
    started = False
    try:
        if stop.is_set():
            raise ValueError("Capture cancelled")
        if mode == "ONESHOT" and await query("AUD:CAP:DUR?") != str(ms):
            raise ValueError("Capture duration changed before START")
        await check_logger(query)
        state = (
            await meter.session.guarded_write(STATUS, "AUD:CAP:START", confirm_start)
        ).split(",")
        started = state[0] in ("REC", "SENDING")
        if not started or len(state) != 10 or state[1:4] != [mode, codec, str(rate)]:
            raise ValueError(
                "Capture start unconfirmed. Check REC ARM, microphone and BLE MTU (241 minimum)."
            )
        progress("Recording • Stop ends streaming or cancels a single capture.")
        async with asyncio.timeout(330 if mode == "STREAM" else ms / 1000 + 60):
            while not done.done():
                meter.session.check_connection()
                if stop.is_set() and started:
                    await query(STATUS, write="AUD:CAP:STOP")
                    started = False
                    if mode == "ONESHOT":
                        raise ValueError("Capture cancelled")
                await asyncio.wait([done], timeout=0.1)
        if done.result():
            raise done.result()
        started = False
        if mode == "ONESHOT" and len(audio.pcm) // 2 not in (
            rate * ms // 1000,
            (rate * ms + 999) // 1000,
        ):
            raise ValueError("Unexpected capture duration. WAV not saved.")
        # Firmware can still be finishing TX when the END notification arrives.
        async with asyncio.timeout(5):
            while True:
                final = (await query(STATUS)).split(",")
                if len(final) != 10 or final[0] not in ("SENDING", "IDLE"):
                    raise ValueError("Unconfirmed capture completion. WAV not saved.")
                if final[0] == "IDLE":
                    break
                await asyncio.sleep(0.05)
        if final[7:9] != [str(len(audio.pcm) // 2), "0"]:
            raise ValueError(
                "Capture count mismatch or dropped samples. WAV not saved."
            )
        if mode == "ONESHOT" and stop.is_set():
            raise ValueError("Capture cancelled")
        return audio.wav()
    finally:
        if started and not meter.session.closed:
            with suppress(Exception):
                await query(STATUS, write="AUD:CAP:STOP")
        with suppress(Exception):
            await client.stop_notify(AUDIO)
