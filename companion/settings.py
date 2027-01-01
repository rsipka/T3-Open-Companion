"""SCPI options for the T3 family, including canonical wire formats."""

import re
from dataclasses import dataclass

TIMES = ("140", "204", "332", "588", "1100", "2116", "4156", "8244")
PAIR = "SENS:AVER:CTIM"
SWITCH = ("0", "1")


@dataclass(frozen=True)
class Setting:
    label: str
    default: str
    choices: tuple[str, ...] = ()
    limits: tuple[int, int] | None = None
    decimals: int = 0

    def accepts(self, value):
        if self.limits:
            if not re.fullmatch(
                r"[0-9]+\.[0-9]{2}" if self.decimals else r"[0-9]+", value
            ):
                return False
            return self.limits[0] <= float(value) <= self.limits[1]
        return value in self.choices


DIRECTION = "SENS:CURR:REV"
REMOTE = "SYST:LOCK"
SCREEN = "SYST:LOCK:SCR"
THEME = "DISP:THEM"
OPTIONAL = {
    "Locks": {
        SCREEN: Setting("Screen lock", "0", SWITCH),
        REMOTE: Setting("Remote lockout", "0", SWITCH),
    },
    "Appearance": {
        THEME: Setting(
            "Colour theme",
            "CLASSIC",
            ("CLASSIC", "DARK", "LIGHT", "AMBER", "GREEN", "VIOLET"),
        ),
        "DISP:BRIG": Setting(
            "Brightness · %", "50", tuple(str(n) for n in range(10, 101, 10))
        ),
        "DISP:FONT": Setting("Font", "PIXEL", ("PIXEL", "SMOOTH")),
        "DISP:UNIT": Setting("Home unit letters", "1", SWITCH),
    },
    "Current direction": {
        DIRECTION: Setting("Polarity mode", "AUTO", ("AUTO", "NORMAL", "REVERSED")),
    },
}

GROUPS = {
    "Meter": {
        "DISP:HOME": Setting("Home layout", "HERO", ("HERO", "MINMAX")),
        "DISP:ROT": Setting("Rotation", "AUTO", ("AUTO", "0", "90", "180", "270")),
        "SENS:AVER:COUN": Setting(
            "INA226 averaging · samples", "4", ("1", "4", "16", "64", "128")
        ),
        "SENS:SAMP:RATE": Setting(
            "Meter sample rate · Hz",
            "100",
            ("10", "20", "25", "50", "100", "125", "200", "250", "333", "500"),
        ),
        PAIR: Setting(
            "Conversion · bus / shunt · µs",
            "1100,1100",
            tuple(f"{a},{b}" for a in TIMES for b in TIMES),
        ),
        "SENS:CURR:DEAD": Setting(
            "Current deadband · mA", "1.00", limits=(0, 10), decimals=2
        ),
    },
    "Vibration": {
        "SENS:VIB:STATE": Setting("Vibration monitor", "0", SWITCH),
        "SENS:VIB:RANG": Setting("Full scale · g", "2", ("2", "4", "8", "16")),
        "SENS:VIB:THR": Setting("RMS threshold · mg", "80", limits=(10, 16000)),
    },
    "Microphone": {
        "SENS:MIC:STATE": Setting("Microphone monitor", "0", SWITCH),
        "SENS:MIC:GAIN": Setting("Analog gain · level", "5", limits=(0, 5)),
        "SENS:MIC:SRAT": Setting(
            "Sample rate · Hz",
            "16000",
            (
                "8000",
                "11025",
                "12000",
                "16000",
                "22050",
                "24000",
                "32000",
                "44100",
                "48000",
            ),
        ),
        "SENS:MIC:DCC": Setting("DC blocker · level", "8", limits=(0, 15)),
        "SENS:MIC:FFT:SIZE": Setting(
            "FFT length · samples", "256", ("64", "128", "256", "512")
        ),
        "SENS:MIC:FFT:WIND": Setting("FFT window", "HANN", ("HANN", "RECT")),
    },
    "Sound zones": {
        "SENS:MIC:LIM:LOW": Setting("Low boundary · dBrel", "40", limits=(0, 104)),
        "SENS:MIC:LIM:HIGH": Setting("High boundary · dBrel", "70", limits=(1, 105)),
        "SENS:MIC:HYST": Setting("Hysteresis · dBrel", "2", limits=(0, 20)),
        "SENS:MIC:DWEL": Setting("Minimum dwell · ms", "300", limits=(0, 10000)),
    },
    "Device logger": {
        "DATA:LOG:MODE": Setting("When full", "CIRC", ("CIRC", "STOP")),
        "DATA:LOG:MAXS": Setting(
            "Maximum file size · bytes", "524288", limits=(16384, 655360)
        ),
        "DATA:LOG:EVEN": Setting("Mirror events to flash", "0", SWITCH),
        "DATA:LOG:INT": Setting(
            "Flash logging interval · ms", "1000", limits=(100, 60000)
        ),
    },
    **OPTIONAL,
}
SETTINGS = {key: spec for group in GROUPS.values() for key, spec in group.items()}
NOTES = {
    "Locks": "Screen lock stays on after disconnect. {screen} to toggle it locally. Remote lockout clears on BLE disconnect. {remote} to clear it locally. Busy operations can also lock the controls.",
    "Appearance": "These preferences are saved on the meter. Change the home layout under Meter. Below 100% brightness the backlight may add 10 and 20 kHz tones to microphone readings.",
    "Current direction": "AUTO uses board detection. NORMAL and REVERSED override detection and affect signed measurements. Verify with a known load. This does not zero the meter or save calibration.",
    "Meter": "The meter sample rate is separate from PC polling. High rates may need shorter conversions or less averaging. Deadband suppresses small currents.",
    "Vibration": "Changing range clears the vibration FIFO and may lower the threshold. Maximum threshold is 1,000 mg per g of range.",
    "Microphone": "Enabling the monitor activates the meter microphone. This app does not start audio capture. Active capture can prevent changes.",
    "Sound zones": "The low boundary must stay below the high boundary. Levels are relative to the meter.",
    "Device logger": "CIRC rotates files and can replace meas.old. STOP ends logging at the limit. Event mirroring rotates events.csv separately. Start and stop under Device logs.",
}
