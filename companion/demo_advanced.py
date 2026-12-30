"""Simulated advanced functions. No local sound input or physical device access."""

import asyncio
import base64
import binascii
import struct
import zlib

from . import calibration as cal
from . import firmware as fw
from .capture import AUDIO


class DemoAdvanced:
    def __init__(self, link):
        self.link = link
        self.cal = {k: cal.coefficients(k, v) for k, v in cal.DEFAULTS.items()}
        self.saved = {}
        self.sequence = 0
        self.config = {
            "AUD:CAP:MODE": "ONESHOT",
            "AUD:CAP:FORM": "ADPCM",
            "AUD:CAP:DUR": "1000",
        }
        self.callback = None
        self.audio_task = None
        self.samples = 0
        self.state = "IDLE"
        self.tared = False
        self.zero = "0,0"
        self.alt = False
        self.stage = bytearray()
        self.total = self.ota = 0
        self.installed = False

    async def start_notify(self, uuid, callback):
        assert uuid == AUDIO
        self.callback = callback

    async def stop_notify(self, uuid):
        self.callback = None
        if self.audio_task:
            self.audio_task.cancel()
            await asyncio.gather(self.audio_task, return_exceptions=True)
        self.state = "IDLE"

    async def silence(self):
        rate = int(self.link.settings["SENS:MIC:SRAT"])
        compressed = self.config["AUD:CAP:FORM"] == "ADPCM"
        stream = self.config["AUD:CAP:MODE"] == "STREAM"
        remaining = (
            rate * 300
            if stream
            else (rate * int(self.config["AUD:CAP:DUR"]) + 999) // 1000
        )
        seq = total = 0

        def emit(flags, data):
            header = struct.pack(
                "<4sHBBHH",
                b"T3A1",
                seq,
                1,
                flags | (128 if compressed else 0),
                rate,
                len(data),
            )
            crc = binascii.crc_hqx(header + data, 65535)
            self.callback(None, header + struct.pack("<H", crc) + data)

        await asyncio.sleep(0.08)
        while remaining and (not seq or self.state == "REC"):
            count = min(441 if compressed else 112, remaining)
            emit(int(not seq), bytes(4 + count // 2 if compressed else count * 2))
            total += count
            self.samples = total
            remaining -= count
            seq += 1
            await asyncio.sleep(count / rate)
        emit(2, struct.pack("<I", total))
        self.state = "IDLE"

    def write(self, key, value):
        if key in self.config:
            self.config[key] = value
        elif key == "AUD:CAP:START":
            if self.callback and self.link.settings["SENS:MIC:STATE"] == "1":
                self.samples = 0
                self.state = "REC"
                self.audio_task = asyncio.create_task(self.silence())
        elif key == "AUD:CAP:STOP":
            self.state = "SENDING"
        elif key in self.cal:
            self.cal[key] = cal.coefficients(key, map(float, value.split(",")))
        elif key.removesuffix(":CLE") in self.cal:
            base = key.removesuffix(":CLE")
            self.cal[base] = cal.coefficients(base, cal.DEFAULTS[base])
        elif key == cal.CURRENT:
            self.zero = f"{self.link.stamp()},0"
        elif key == cal.PRESSURE:
            self.alt = True
        elif key in (cal.TARE, cal.TARE + ":CLE"):
            self.tared = key == cal.TARE
        elif key == "CAL:STOR":
            self.saved = self.cal.copy()
            self.sequence += 1
        elif key == "CAL:LOAD":
            self.cal = self.saved.copy()
        elif key == "SYST:OTA:BEG":
            n, _, clear = value.split(",")
            assert clear == "0"
            self.total = int(n)
            self.stage.clear()
            self.ota = 1
        elif key == "SYST:OTA:DATA":
            offset, encoded = value.split(",")
            assert int(offset) == len(self.stage)
            self.stage.extend(base64.b64decode(encoded.strip('"'), validate=True))
        elif key == "SYST:OTA:ABOR":
            self.ota = self.total = 0
            self.stage.clear()
        elif key == "SYST:OTA:COMM":
            assert self.ota == 2
            self.installed = True
        else:
            return False
        return True

    def reply(self, cmd):
        key = cmd[:-1]
        if key in self.config or key in self.cal:
            return self.config.get(key, self.cal.get(key))
        if cmd == "AUD:CAP:STAT?":
            return f"{self.state},{self.config['AUD:CAP:MODE']},{self.config['AUD:CAP:FORM']},{self.link.settings['SENS:MIC:SRAT']},1,1800,0,{self.samples},0,0"
        if cmd == "CAL:STAT?":
            return f"VALID={int(bool(self.sequence))},SEQ={self.sequence},MASK=0x03,SRC=A,IMU_TS=0,RIPP_TS=0,TRIM_TS=0"
        if cmd == "CAL:OEM?":
            return (
                "VALID=1,VGAIN=1.000000,IGAIN=1.000000,VOFF_V=0.000000,IZERO_A=0.000000"
            )
        if cmd == "MEAS:ORI:STATE?":
            return f"TRACK,REL{int(self.tared)}"
        if cmd == "MEAS:ALT?" and self.alt:
            return "0.0"
        if cmd == "SENS:CURR:ZERO:TIME?":
            return self.zero
        position = f"{len(self.stage)},{self.total},0x{zlib.crc32(self.stage):08X}"
        if cmd == fw.STATUS:
            return f"{self.ota},1,{position},{int(self.ota == 2)}"
        if cmd == "SYST:OTA:POS?":
            return f"{self.ota},{position},0"
        if cmd == "SYST:OTA:VER?":
            image = fw.inspect_image(bytes(self.stage))
            self.ota = 2
            return f'1,{image.length},0x{image.crc:X},0x{image.dcrc:X},1,"ok"'
        if cmd == "SYST:DIAG?":
            return "0"
        if cmd == "SYST:DIAG:LOOP?":
            return "10"
        if cmd.startswith("DIAG:"):
            return {
                "DIAG:MEM?": "HEAP_FREE=65536,HEAP_USED=32768",
                "DIAG:UI:STAT?": "PAGE=HOME,ROT=0",
                "DIAG:ROT?": "AUTO",
                "DIAG:CRAS?": "NONE",
                "DIAG:OTA:LAST?": "SIMULATOR",
            }.get(cmd, "SIMULATED")
