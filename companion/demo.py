import asyncio
import math
import re
import time
from collections import deque

from .demo_advanced import DemoAdvanced
from .management import LOG_FILES, RECORD, crc8
from .models import B50, T3_BOARD
from .settings import DIRECTION, REMOTE, SCREEN, SETTINGS, THEME
from .transport import ReplyReader


class Demo:
    def __init__(self, board=T3_BOARD):
        self.board = board
        self.polarity = "OK"
        self.reader = ReplyReader()
        self.settings = {k: spec.default for k, spec in SETTINGS.items()}
        self.settings["SENS:CURR:DEAD"] = board.deadband_ma
        if board == B50:
            self.settings.pop("DISP:FONT")
        self.settings[DIRECTION] = "0"
        self.settings[DIRECTION + ":AUTO"] = "1"
        self.logs = {
            "events.csv": b"ts_ms,synced,sev,src,tag,v1,v2\n"
            + b"".join(f"{i * 1000},0,6,SYS,DEMO,0,0\n".encode() for i in range(100))
        }
        self.start = time.monotonic()
        self.client = DemoAdvanced(self)
        self.clock = None
        self.active = False
        self.events = deque(
            ["0,0,6,SYS,BOOT,0,0", "50,0,6,PWR,LOAD_ON,5000,100"], maxlen=64
        )
        self.next_record = 0
        self.extrema = {}
        self.last = 0
        self.ah = self.wh = 0

    async def open(self):
        pass

    async def close(self):
        await self.client.stop_notify(None)
        self.reader.feed_eof()

    async def send(self, data):
        await asyncio.sleep(0.035)
        cmd = data.decode().strip().upper()
        if "?" not in cmd:
            key, _, value = cmd.partition(" ")
            if self.client.write(key, data.decode().strip().partition(" ")[2]):
                return
            if key == "SYST:TIME:EPOCH":
                self.clock = float(value) - time.monotonic()
                self.event("TIME_SYNC")
            elif key == "DATA:LOG:START":
                self.active = True
                self.next_record = 0
                self.event("LOG_START")
            elif key == "DATA:LOG:STOP":
                self.active = False
                self.event("LOG_STOP")
            elif key == "DATA:LOG:CLEAR":
                if not self.active:
                    for name in LOG_FILES:
                        self.logs.pop(name, None)
                    self.event("LOG_CLEAR")
            else:
                if key == "SENS:VIB:RANG":
                    self.settings["SENS:VIB:THR"] = str(
                        min(int(value) * 1000, int(self.settings["SENS:VIB:THR"]))
                    )
                if key == DIRECTION:
                    self.settings[DIRECTION + ":AUTO"] = "0"
                    self.polarity = "OK"
                if key == DIRECTION + ":AUTO" and value == "1":
                    self.settings[DIRECTION] = "0"
                self.settings[key] = value
                self.event("CONFIG")
            return
        answer = self.reply(cmd)
        self.reader.feed_data((answer + "\n").encode())

    def stamp(self):
        return int(
            (time.monotonic() + (self.clock if self.clock is not None else -self.start))
            * 1000
        )

    def event(self, tag):
        entry = f"{self.stamp()},{int(self.clock is not None)},6,SYS,{tag},0,0"
        self.events.append(entry)
        if self.settings["DATA:LOG:EVEN"] == "1":
            self.logs["events.csv"] = (
                self.logs.get("events.csv", b"") + (entry + "\n").encode()
            )

    def reply(self, cmd):
        advanced = self.client.reply(cmd)
        if advanced is not None:
            return advanced
        if cmd == "SYST:LOG:COUN?":
            return f"{len(self.events)},0"
        if cmd == "SYST:LOG:POP?":
            return self.events.popleft() if self.events else "EMPTY"
        if cmd == "SYST:TIME:EPOCH?":
            return f"{self.stamp() / 1000:.3f}" if self.clock is not None else "0.000"
        if cmd == "SYST:TIME:SYNC?":
            return str(int(self.clock is not None))
        if cmd == "SYST:UPT?":
            return f"{time.monotonic() - self.start:.3f}"
        if cmd == "SYST:INFO:BUILD?":
            return "0.6.1+simulator"
        if cmd == "SYST:INFO:URL?":
            return "https://github.com/ksstech/ate-atorch-t3-open"
        if cmd == "SYST:COMM:BLE:STATE?":
            return "SIMULATED"
        if cmd == "MMEM:STAT?":
            return "MOUNTED=1,USED_BLK=1,TOTAL_BLK=176,FREE_B=716800,TOTAL_B=720896"
        if cmd == "SYST:HELP:HEADERS?":
            paths = [
                "SYSTem:LOCK[:STATe]",
                "SYSTem:LOCK:SCReen",
                "DISPlay:THEMe",
                "DISPlay:BRIGhtness" if self.board == B50 else "DISPlay:FONT",
                "DISPlay:UNITs",
                "SENSe:CURRent:REVerse",
                "SENSe:CURRent:REVerse:AUTO",
            ]
            return ",".join(
                [
                    *(["TRACe:STATus?", "TRACe:DATA?"] if self.board == B50 else []),
                    "*IDN?",
                    "FETCh?",
                    "SENSe:CURRent:REVerse:BOARD?",
                    "SYSTem:LOCK:REASon?",
                    "DISPlay:THEMe:CATalog?",
                    "SYSTem:DIAGnostic:MEMory:PEAK?",
                    "SYSTem:DIAGnostic:STACk?",
                    *(item for path in paths for item in (path, path + "?")),
                ]
            )
        if cmd == "DISP:THEM:CAT?":
            names = list(SETTINGS[THEME].choices)
            if self.board == B50:
                names.insert(1, "BLACK")
            return ",".join(names)
        if self.board == B50 and cmd == "TRAC:STAT?":
            rate = int(self.settings["SENS:SAMP:RATE"])
            return f"5000,5000,{rate},{5000000 // rate}"
        if self.board == B50 and cmd.startswith("TRAC:DATA?"):
            args = cmd.partition(" ")[2].split(",")
            start = int(args[0] or 0)
            count = int(args[1]) if len(args) > 1 else 12
            sign = 1 if self.settings[DIRECTION] == "1" else -1
            rows = [
                f";{5000 + 2 * (i % 9)},{sign * (420 + 2 * (i % 11))}"
                for i in range(start, min(5000, start + count))
            ]
            return f"{len(rows)},5000" + "".join(rows)
        if cmd == "SYST:LOCK:REAS?":
            return (
                ",".join(
                    flag
                    for key, flag in ((REMOTE, "REMOTE"), (SCREEN, "LOCAL"))
                    if self.settings[key] == "1"
                )
                or "NONE"
            )
        if cmd == "SYST:LOCK?":
            return str(int(self.reply("SYST:LOCK:REAS?") != "NONE"))
        if cmd == "SYST:DIAG:MEM:PEAK?":
            return "FREE=50000,FLOOR=40000,PEAK_USED=60000,TOTAL=100000,PORT_FREE=50000,PORT_MIN=40000,PORT_PEAK=60000,SAME=1,PROBES=2"
        if cmd == "SYST:DIAG:STAC?":
            return ",".join(
                f"{task}=512/512/1024/0" for task in ("SAMPLER", "AUDIO", "SCPI", "UI")
            )
        if cmd == "SENS:CURR:REV:BOARD?":
            return f"UNKNOWN,{self.polarity}"
        if cmd == "*IDN?":
            return f"ATORCH,{self.board.name},SIMULATOR,0.6.1-demo"
        if cmd in (
            "MEAS:VOLT:DPL?",
            "MEAS:VOLT:DPLUS?",
            "MEAS:VOLT:DMIN?",
            "MEAS:VOLT:DMINUS?",
        ):
            return "2.1" if self.board.usb_data else "9.91E37"
        if cmd in ("FETCH?", "FETC?"):
            t = time.monotonic() - self.start
            v = 5 + 0.024 * math.sin(3 * t)
            a = -0.42 + 0.18 * math.sin(1.4 * t)
            if self.settings[DIRECTION] == "1":
                a = -a
            w = v * abs(a)
            self.ah += abs(a) * (t - self.last) / 3600
            self.wh += w * (t - self.last) / 3600
            self.last = t
            if self.active and t >= self.next_record:
                self.next_record = t + int(self.settings["DATA:LOG:INT"]) / 1000
                raw = RECORD.pack(
                    self.stamp(),
                    round(v * 1e6),
                    round(a * 1e6),
                    round(w * 1e6),
                    round(250 + 10 * math.sin(t / 5)),
                    6
                    + int(self.clock is not None)
                    + (8 if self.polarity == "FALLBACK" else 0),
                    0,
                )[:-1]
                old = self.logs.get("meas.bin", b"")
                if len(old) + 24 > int(self.settings["DATA:LOG:MAXS"]):
                    if self.settings["DATA:LOG:MODE"] == "STOP":
                        self.active = False
                    else:
                        self.logs["meas.old"] = old
                        old = b""
                if self.active:
                    self.logs["meas.bin"] = old + raw + bytes([crc8(raw)])
            for key, number in (("VOLT", v), ("CURR", abs(a)), ("POW", w)):
                if number > self.extrema.get("MEAS:" + key + ":MAX?", -1):
                    self.extrema["MEAS:" + key + ":MAX?"] = number
                    self.extrema["SENS:PEAK:" + key + ":TIME?"] = f"{int(t * 1000)},0"
            self.extrema["MEAS:VOLT:MIN?"] = min(
                v, self.extrema.get("MEAS:VOLT:MIN?", v)
            )
            usb = "2.1,2.1" if self.board.usb_data else "9.91E37,9.91E37"
            return f"{v:.6f},{a:.6f},{w:.6f},{self.ah:.6f},{self.wh:.6f},{usb},{25 + math.sin(t / 5):.1f}"
        if cmd in self.extrema:
            return str(self.extrema[cmd])
        if cmd.startswith(("MEAS:", "SENS:TIME", "SENS:CURR:ZERO", "SENS:SAMP:STATUS")):
            return self.measure(cmd)
        if cmd[:-1] in self.settings:
            return self.settings[cmd[:-1]] + (",0" if cmd == "DISP:ROT?" else "")
        if cmd == "DATA:LOG:STAT?":
            size = len(self.logs.get("meas.bin", b""))
            return f"ACTIVE={int(self.active)},INT_MS={self.settings['DATA:LOG:INT']},MODE={self.settings['DATA:LOG:MODE']},RECS={size // 24},BYTES={size},DROPS=0,EVENTS={self.settings['DATA:LOG:EVEN']}"
        if cmd.startswith("MMEM:CAT?"):
            return "4096,716800" + "".join(
                f',"{k},F,{len(v)}"' for k, v in self.logs.items()
            )
        match = re.fullmatch(r'MMEM:DATA:HEX\? "/LOG/(.+)",(\d+),(\d+)', cmd)
        if match:
            name, offset, count = match.groups()
            data = self.logs[name.lower()]
            end = int(offset) + int(count)
            chunk = data[int(offset) : end]
            return f"{len(chunk)},{int(end >= len(data))},{chunk.hex().upper()}"
        return ""

    def measure(self, cmd):
        t = time.monotonic() - self.start
        wave = math.sin(t)
        x, y, z = int(180 * wave), int(120 * math.cos(t)), 980
        rate = int(self.settings["SENS:SAMP:RATE"])
        if cmd.startswith("MEAS:MIC:"):
            if self.settings["SENS:MIC:STATE"] == "0":
                return "OFF" if cmd == "MEAS:MIC:ZONE?" else ""
            level = int(54 + 23 * wave)
            freq = 900 + 180 * math.sin(3 * t)
            if cmd == "MEAS:MIC:SPEC?":
                peak = freq * 64 / int(self.settings["SENS:MIC:SRAT"])
                return ",".join(
                    str(
                        int(
                            6
                            + level * math.exp(-((i + 0.5 - peak) ** 2))
                            + 4 * math.sin(t + i)
                        )
                    )
                    for i in range(32)
                )
            return {
                "MEAS:MIC:ZONE?": "HIGH"
                if level >= int(self.settings["SENS:MIC:LIM:HIGH"])
                else "LOW"
                if level < int(self.settings["SENS:MIC:LIM:LOW"])
                else "MID",
                "MEAS:MIC:LEV?": str(level),
                "MEAS:MIC:FREQ?": f"{freq:.1f}",
            }.get(cmd, "")
        if (
            cmd in ("MEAS:VIB:RMS?", "MEAS:VIB:PEAK?")
            and self.settings["SENS:VIB:STATE"] == "0"
        ):
            return ""
        return {
            "MEAS:VOLT:RIPP?": f"{0.065 + 0.02 * wave:.6f}",
            "MEAS:FREQ:RIPP?": f"{1000 + 12 * wave:.1f}",
            "MEAS:PRES?": f"{1005 + 0.25 * wave:.2f}",
            "MEAS:ALT?": f"{68.9 - 2.1 * wave:.1f}",
            "MEAS:VIB:RMS?": str(int(45 + 30 * wave)),
            "MEAS:VIB:PEAK?": str(int(105 + 50 * wave)),
            "MEAS:VIB:ACC?": f"{x},{y},{z},{int(math.hypot(x, y, z))}",
            "MEAS:ORI?": f"{-x * 0.058:.1f},{y * 0.058:.1f},{math.hypot(x, y) * 0.058:.1f}",
            "MEAS:ORI:STATE?": "TRACK,REL0",
            "SENS:TIME?": f"{t:.3f}",
            "SENS:TIME:SESS?": f"{t:.3f}",
            "SENS:CURR:ZERO:TIME?": "0,0",
            "SENS:SAMP:STATUS?": f"CFG={rate},REAL={rate},PER_US={1000000 // rate},LOOP_MAX_US=350,YIELD=0",
        }.get(cmd, "")
