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
            return f"{v:.6f},{a:.6f},{w:.6f},{self.ah:.6f},{self.wh:.6f},2.1,2.1,{25 + math.sin(t / 5):.1f}"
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
