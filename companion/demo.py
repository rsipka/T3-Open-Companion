import asyncio
import math
import re
import time

from .settings import SETTINGS


class Demo:
    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.settings = {k: spec.default for k, spec in SETTINGS.items()}
        self.logs = {
            "events.csv": b"ts_ms,event\n"
            + b"".join(f"{i * 1000},DEMO\n".encode() for i in range(100))
        }
        self.start = time.monotonic()
        self.extrema = {}
        self.last = 0
        self.ah = self.wh = 0

    async def open(self):
        pass

    async def close(self):
        self.reader.feed_eof()

    async def send(self, data):
        await asyncio.sleep(0.035)
        cmd = data.decode().strip().upper()
        if "?" not in cmd:
            key, value = cmd.split()
            if key == "SENS:VIB:RANG":
                self.settings["SENS:VIB:THR"] = str(
                    min(int(value) * 1000, int(self.settings["SENS:VIB:THR"]))
                )
            self.settings[key] = value
            return
        answer = self.reply(cmd)
        self.reader.feed_data((answer + "\n").encode())

    def reply(self, cmd):
        if cmd == "*IDN?":
            return "ATORCH,T3,SIMULATOR,0.6.1-demo"
        if cmd in ("FETCH?", "FETC?"):
            t = time.monotonic() - self.start
            v = 5 + 0.024 * math.sin(3 * t)
            a = -0.42 + 0.18 * math.sin(1.4 * t)
            w = v * abs(a)
            self.ah += abs(a) * (t - self.last) / 3600
            self.wh += w * (t - self.last) / 3600
            self.last = t
            for key, number in (("VOLT", v), ("CURR", abs(a)), ("POW", w)):
                if number > self.extrema.get("MEAS:" + key + ":MAX?", -1):
                    self.extrema["MEAS:" + key + ":MAX?"] = number
                    self.extrema["SENS:PEAK:" + key + ":TIME?"] = f"{int(t * 1000)},0"
            self.extrema["MEAS:VOLT:MIN?"] = min(
                v, self.extrema.get("MEAS:VOLT:MIN?", v)
            )
            return f"{v:.6f},{a:.6f},{w:.6f},{self.ah:.6f},{self.wh:.6f},2.1,2.1,{25 + math.sin(t / 5):.1f}"
        if cmd in self.extrema:
            return str(self.extrema[cmd])
        if cmd.startswith(("MEAS:", "SENS:TIME", "SENS:CURR:ZERO", "SENS:SAMP:STATUS")):
            return self.measure(cmd)
        if cmd[:-1] in self.settings:
            return self.settings[cmd[:-1]] + (",0" if cmd == "DISP:ROT?" else "")
        if cmd == "DATA:LOG:STAT?":
            return "ACTIVE=0,INT_MS=1000,MODE=CIRC,RECS=0,BYTES=0,DROPS=0,EVENTS=0"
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
