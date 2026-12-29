"""Additional v0.6.1 measurements. Each query owns one or more output fields."""

import math
from datetime import UTC, datetime

from .settings import SETTINGS

# Graph name, display unit, colour, decimal places
CHANNELS = {
    "ripple_vpp": ("Ripple", "Vpp", "#ffc67a", 6),
    "ripple_hz": ("Ripple freq.", "Hz", "#81bcff", 1),
    "pressure_hpa": ("Pressure", "hPa", "#6ae2cb", 2),
    "altitude_m": ("Altitude", "m", "#cbb4ff", 1),
    "accel_x_mg": ("Accel X", "mg", "#ff9c95", 0),
    "accel_y_mg": ("Accel Y", "mg", "#6ae2cb", 0),
    "accel_z_mg": ("Accel Z", "mg", "#81bcff", 0),
    "accel_total_mg": ("Accel total", "mg", "#ffc67a", 0),
    "pitch_deg": ("Pitch", "°", "#ff9c95", 1),
    "roll_deg": ("Roll", "°", "#81bcff", 1),
    "tilt_deg": ("Tilt", "°", "#6ae2cb", 1),
    "vibration_rms_mg": ("Vibration RMS", "mg", "#ffc67a", 0),
    "vibration_peak_mg": ("Vibration peak", "mg", "#ff9c95", 0),
    "sound_dbrel": ("Sound level", "dBrel", "#6ae2cb", 0),
    "sound_hz": ("Dominant tone", "Hz", "#cbb4ff", 1),
    "min_volts": ("Min voltage", "V", "#6ae2cb", 6),
    "max_volts": ("Max voltage", "V", "#6ae2cb", 6),
    "max_abs_amps": ("Peak |current|", "A", "#81bcff", 6),
    "max_watts": ("Peak power", "W", "#ffc67a", 6),
    "load_s": ("Load time", "s", "#d4eb81", 3),
    "session_s": ("Session time", "s", "#cbb4ff", 3),
    "actual_hz": ("Sampler rate", "Hz", "#7ee4ff", 0),
}
BANDS = tuple(f"band_{i:02}" for i in range(1, 33))
GROUPS = {
    "Ripple": {"MEAS:VOLT:RIPP?": ("ripple_vpp",), "MEAS:FREQ:RIPP?": ("ripple_hz",)},
    "Environment": {"MEAS:PRES?": ("pressure_hpa",), "MEAS:ALT?": ("altitude_m",)},
    "Motion": {
        "MEAS:VIB:ACC?": ("accel_x_mg", "accel_y_mg", "accel_z_mg", "accel_total_mg"),
        "MEAS:ORI?": ("pitch_deg", "roll_deg", "tilt_deg"),
        "MEAS:ORI:STATE?": ("orientation", "reference"),
    },
    "Vibration": {
        "MEAS:VIB:RMS?": ("vibration_rms_mg",),
        "MEAS:VIB:PEAK?": ("vibration_peak_mg",),
    },
    "Audio": {
        "MEAS:MIC:ZONE?": ("zone",),
        "MEAS:MIC:LEV?": ("sound_dbrel",),
        "MEAS:MIC:FREQ?": ("sound_hz",),
        "SENS:MIC:SRAT?": ("audio_rate_hz",),
        "MEAS:MIC:SPEC?": BANDS,
    },
    "Session": {
        "MEAS:VOLT:MIN?": ("min_volts",),
        "MEAS:VOLT:MAX?": ("max_volts",),
        "MEAS:CURR:MAX?": ("max_abs_amps",),
        "MEAS:POW:MAX?": ("max_watts",),
        "SENS:TIME?": ("load_s",),
        "SENS:TIME:SESS?": ("session_s",),
        "SENS:PEAK:VOLT:TIME?": ("voltage_peak_ms", "voltage_peak_synced"),
        "SENS:PEAK:CURR:TIME?": ("current_peak_ms", "current_peak_synced"),
        "SENS:CURR:ZERO:TIME?": ("current_zero_ms", "current_zero_synced"),
        "SENS:SAMP:STATUS?": (
            "configured_hz",
            "actual_hz",
            "period_us",
            "loop_max_us",
            "yield_count",
        ),
    },
}
QUERIES = {cmd: fields for group in GROUPS.values() for cmd, fields in group.items()}
# Use one timestamp per reply in memory, even for the 32-band vector.
FIELD_QUERY = {field: cmd for cmd, fields in QUERIES.items() for field in fields}
FIELDS = tuple(FIELD_QUERY)


def parse(cmd, line):
    fields = QUERIES[cmd]
    parts = line.split(",")
    if len(parts) != len(fields) or not line:
        raise ValueError("Missing or incomplete measurement")
    if fields == BANDS:
        values = list(map(int, parts))
        if not all(0 <= v <= 100 for v in values):
            raise ValueError("Invalid spectrum")
    elif fields[0] == "audio_rate_hz":
        if not SETTINGS["SENS:MIC:SRAT"].accepts(line):
            raise ValueError("Invalid microphone rate")
        values = [int(line)]
    elif fields[0] == "zone":
        if line not in {"LOW", "MID", "HIGH", "OFF"}:
            raise ValueError("Invalid sound zone")
        values = parts
    elif fields[0] == "orientation":
        if parts[0] not in {"NOIMU", "MOTION", "LEVEL", "TRACK"} or parts[1] not in {
            "REL0",
            "REL1",
        }:
            raise ValueError("Invalid orientation")
        values = parts
    elif fields[0].endswith("_ms"):
        if (
            not parts[0].isascii()
            or not parts[0].isdigit()
            or parts[1] not in {"0", "1"}
        ):
            raise ValueError("Invalid device timestamp")
        values = list(map(int, parts))
    elif fields[0] == "configured_hz":
        status = dict(p.split("=", 1) for p in parts)
        names = ("CFG", "REAL", "PER_US", "LOOP_MAX_US", "YIELD")
        if set(status) != set(names):
            raise ValueError("Incomplete sampler status")
        values = [int(status[name]) for name in names]
    else:
        values = list(map(float, parts))
        for index, value in enumerate(values):
            if not math.isfinite(value) or abs(value) >= 9e37:
                values[index] = None
        if fields[0] == "sound_dbrel" and not (
            values[0] is not None and 0 <= values[0] <= 105
        ):
            raise ValueError("Invalid sound level")
    return dict(zip(fields, values, strict=True))


def timestamp(ms, synced):
    if ms is None or (not ms and not synced):
        return "—"
    if not synced:
        return f"{ms / 1000:.3f} s uptime"
    try:
        return (
            datetime.fromtimestamp(ms / 1000, UTC)
            .isoformat(sep=" ", timespec="milliseconds")
            .replace("+00:00", " UTC")
        )
    except (ValueError, OverflowError, OSError):
        return "—"


async def acquire(query, groups, channels, errors=None):
    """Deduplicate shared vector queries and keep unavailable channels empty."""
    if errors is None:
        errors = {}
    data = {}
    failures = []
    for group, commands in GROUPS.items():
        selected = [
            cmd
            for cmd, fields in commands.items()
            if group in groups or channels.intersection(fields)
        ]
        if not selected:
            continue
        if group == "Vibration":
            state = await query("SENS:VIB:STATE?")
            if state != "1":
                failures.append("Vibration off or unavailable")
                continue
        if group == "Audio" and "MEAS:MIC:ZONE?" not in selected:
            selected.insert(0, "MEAS:MIC:ZONE?")
        for cmd in selected:
            # Repeated unsupported queries can fill the device error queue.
            if errors.get(cmd, 0) >= 3:
                failures.append(cmd + " paused")
                continue
            line = await query(cmd)
            try:
                data.update(parse(cmd, line))
            except ValueError:
                errors[cmd] = errors.get(cmd, 0) + 1
                failures.append(cmd)
                continue
            errors.pop(cmd, None)
            if cmd == "MEAS:MIC:ZONE?" and data["zone"] == "OFF":
                failures.append("Microphone off or warming up")
                break
    return data, failures
