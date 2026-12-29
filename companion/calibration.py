"""Read-only reports and explicit calibration operations for firmware v0.6.1."""

import asyncio
import math

from .management import fields

DIAGNOSTICS = {
    "Instrument": "*IDN?",
    "Build": "SYST:INFO:BUILD?",
    "Sampler loop (ms)": "SYST:DIAG:LOOP?",
    "Memory": "DIAG:MEM?",
    "Screen": "DIAG:UI:STAT?",
    "Rotation": "DIAG:ROT?",
    "LCD timing": "DIAG:LCD:INFO?",
    "Bus 0 mode": "DIAG:I2C:MODE? BUS0",
    "Bus 0 counters": "DIAG:I2C:STAT? BUS0",
    "Bus 1 mode": "DIAG:I2C:MODE? BUS1",
    "Bus 1 counters": "DIAG:I2C:STAT? BUS1",
    "Microphone": "DIAG:MIC:REGS?",
    "Audio link": "DIAG:AUD:BENC?",
    "Bluetooth": "SYST:COMM:BLE:STATE?",
    "Storage": "MMEM:STAT?",
    "Last update": "DIAG:OTA:LAST?",
    "Crash record": "DIAG:CRAS?",
}
IMU = "SENS:ACC:CAL"
RIPPLE = "SENS:RIPP:CAL"
CURRENT = "SENS:CURR:ZERO"
PRESSURE = "SENS:PRES:ZERO"
TARE = "SENS:ORI:ZERO"
REPORT = {
    "Factory (read only)": "CAL:OEM?",
    "Saved calibration": "CAL:STAT?",
    "Accelerometer": IMU + "?",
    "Ripple": RIPPLE + "?",
    "Current zero time": CURRENT + ":TIME?",
    "Orientation": "MEAS:ORI:STATE?",
    "Pressure (hPa)": "MEAS:PRES?",
    "Altitude (m)": "MEAS:ALT?",
}
ACTIONS = {
    "Zero current": CURRENT,
    "Zero altitude": PRESSURE,
    "Tare orientation": TARE,
    "Clear tare": TARE + ":CLE",
    "Set accelerometer": IMU,
    "Set ripple": RIPPLE,
    "Reset accelerometer in RAM": IMU + ":CLE",
    "Reset ripple in RAM": RIPPLE + ":CLE",
    "Store active calibration": "CAL:STOR",
    "Load saved calibration": "CAL:LOAD",
}
PARAMS = {
    IMU: [
        ("X offset (mg)", -250, 250, 2),
        ("Y offset (mg)", -250, 250, 2),
        ("Z offset (mg)", -250, 250, 2),
        ("X gain", 0.85, 1.15, 4),
        ("Y gain", 0.85, 1.15, 4),
        ("Z gain", 0.85, 1.15, 4),
    ],
    RIPPLE: [
        ("Gain", 0.1, 10, 4),
        ("Offset (mV)", -100, 100, 2),
        ("High pass (Hz)", 0, 5000, 1),
        ("Low pass (Hz)", 0, 500000, 1),
    ],
}
DEFAULTS = {IMU: (0, 0, 0, 1, 1, 1), RIPPLE: (1, 0, 0, 0)}


def coefficients(key, values):
    parts = []
    for value, (_, lo, hi, digits) in zip(values, PARAMS[key], strict=True):
        if not lo <= value <= hi:
            raise ValueError("Invalid calibration coefficient")
        parts.append(f"{value:.{digits}f}")
    return ",".join(parts)


async def snapshot(query, cmd):
    key = cmd.removesuffix(":CLE")
    if key in PARAMS:
        return coefficients(key, map(float, (await query(key + "?")).split(",")))
    if key == CURRENT:
        stamp = await query(CURRENT + ":TIME?")
        ms, sync = stamp.split(",")
        if not ms.isdigit() or sync not in ("0", "1"):
            raise ValueError("No current zero timestamp")
        return stamp
    if key == TARE:
        state, rel = (await query("MEAS:ORI:STATE?")).split(",")
        if state not in ("LEVEL", "TRACK") or rel not in ("REL0", "REL1"):
            raise ValueError("Keep the meter stationary and check the IMU.")
        return rel
    if key == PRESSURE:
        pressure = float(await query("MEAS:PRES?"))
        if not 300 < pressure < 2000:
            raise ValueError("Pressure unavailable")
        return "Barometer available"
    if cmd not in ("CAL:STOR", "CAL:LOAD"):
        raise ValueError("Unsupported operation")
    status = fields(await query("CAL:STAT?"))
    if status["VALID"] not in ("0", "1") or not status["SEQ"].isdigit():
        raise ValueError("Unknown calibration status")
    if cmd == "CAL:LOAD" and status["VALID"] != "1":
        raise ValueError("No saved calibration")
    return (
        int(status["SEQ"]),
        await snapshot(query, IMU),
        await snapshot(query, RIPPLE),
    )


async def apply(query, cmd, before, values=()):
    if await snapshot(query, cmd) != before:
        raise ValueError("Calibration changed. Read it again.")
    key = cmd.removesuffix(":CLE")
    if key in PARAMS:
        target = coefficients(key, DEFAULTS[key] if key != cmd else values)
        write = cmd if key != cmd else cmd + " " + target
        if await query(key + "?", write=write) != target:
            raise ValueError("Coefficient readback mismatch")
    elif key == CURRENT:
        for i in range(32):
            stamp = await query(CURRENT + ":TIME?", write=cmd if i == 0 else None)
            if (
                stamp != before
                and stamp
                and stamp.split(",")[0] != "0"
                and await snapshot(query, cmd) == stamp
            ):
                return "New current zero timestamp confirmed. Check polarity under a known load."
            await asyncio.sleep(0.1)
        raise ValueError("Current zero completion unconfirmed")
    elif key == TARE:
        target = "REL1" if cmd == TARE else "REL0"
        if target == before:
            raise ValueError("Already in that state. Clear the tare before repeating.")
        await query("MEAS:ORI:STATE?", write=cmd)
        await asyncio.sleep(0.25)
        if await snapshot(query, cmd) != target:
            raise ValueError("Tare state not confirmed")
    elif key == PRESSURE:
        await query("MEAS:ALT?", write=cmd)
        await asyncio.sleep(0.35)
        altitude = float(await query("MEAS:ALT?"))
        if not math.isfinite(altitude) or abs(altitude) > 2:
            raise ValueError("Altitude did not approach zero")
        return f"Altitude now {altitude:.1f} m. Firmware has no QNH readback."
    else:
        status = fields(await query("CAL:STAT?", write=cmd))
        if status["VALID"] != "1":
            raise ValueError("No valid flash calibration")
        if cmd == "CAL:LOAD":
            return "Load requested. Review the active coefficients below. Firmware exposes no load acknowledgement."
        if int(status["SEQ"]) <= before[0]:
            raise ValueError("Flash sequence did not advance")
    return "Calibration readback confirmed."
