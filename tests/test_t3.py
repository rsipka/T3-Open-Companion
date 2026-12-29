import pytest

from companion.demo import Demo
from companion.t3 import T3, catalog, snapshot
from companion.transport import Session


def test_snapshot():
    m = snapshot("4.992000,-0.002000,0.009984,0.1,0.24,2.1,1.9,24.2")
    assert m.amps == -0.002 and m.ohms == 2496 and m.watt_hours == 0.24
    assert snapshot("5,-0.000999,0,0,0,0,0,21").ohms is None


@pytest.mark.parametrize(
    "line", ["", "-200", "0,0,1", "0,1,nan,3,4,5,6,7", "0,1,2,3,4,5,6,9.91E37"]
)
def test_bad_samples(line):
    with pytest.raises(ValueError):
        snapshot(line)


def test_catalog():
    assert catalog('1024,256,"meas.bin,F,128","folder,D,0","events.old,F,52"') == {
        "meas.bin": 128,
        "events.old": 52,
    }
    assert catalog("0,256") == {}
    with pytest.raises(ValueError):
        catalog('0,256,"../ota,F,44"')


async def test_download():
    demo = Demo()
    t3 = T3(Session(demo))
    name, size = next(iter((await t3.files()).items()))
    seen = []
    assert await t3.download(name, size, seen.append) == demo.logs[name]
    assert seen[0] == 96 and seen[-1] == 2 * size
    with pytest.raises(ValueError):
        await t3.download(name, size - 1, seen.append)


async def test_short_chunk():
    demo = Demo()
    demo.logs = {"x": b"abc"}
    reply = demo.reply
    demo.reply = lambda cmd: "1,1,41" if cmd.startswith("MMEM:DATA") else reply(cmd)
    with pytest.raises(ValueError):
        await T3(Session(demo)).download("x", 3, print)


@pytest.mark.parametrize(
    ("key", "value"), [("SENS:AVER:COUN", "16"), ("SENS:SAMP:RATE", "50")]
)
async def test_sampling_options(key, value):
    demo = Demo()
    profile = T3(Session(demo))
    assert await profile.setting(key) != value
    assert await profile.setting(key, value) == value
    with pytest.raises(ValueError):
        await profile.setting(key, "9999")
    assert demo.settings[key] == value


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SENS:AVER:CTIM", "204,8244"),
        ("SENS:CURR:DEAD", "0.05"),
        ("SENS:VIB:THR", "1000"),
        ("SENS:MIC:FFT:WIND", "RECT"),
        ("SENS:MIC:LIM:HIGH", "95"),
        ("DATA:LOG:INT", "60000"),
    ],
)
async def test_extended_settings(key, value):
    meter = T3(Session(Demo()))
    assert await meter.setting(key, value) == value
    assert await meter.setting(key) == value


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("SENS:AVER:CTIM", "140,1337"),
        ("SENS:CURR:DEAD", "10.01"),
        ("SENS:MIC:STATE", "1;*RST"),
        ("SENS:VIB:THR", "9"),
        ("DATA:LOG:INT", "60001"),
    ],
)
async def test_invalid_setting_never_sent(key, bad):
    demo = Demo()
    before = demo.settings.copy()
    with pytest.raises(ValueError):
        await T3(Session(demo)).setting(key, bad)
    assert demo.settings == before


@pytest.mark.parametrize(
    "name,flag",
    [
        ("meas.bin", "ACTIVE"),
        ("meas.old", "ACTIVE"),
        ("events.csv", "EVENTS"),
        ("events.old", "EVENTS"),
    ],
)
async def test_active_writer_blocks_download(name, flag):
    demo = Demo()
    demo.logs = {name: b"x"}
    reply = demo.reply
    demo.reply = lambda cmd: reply(cmd).replace(flag + "=0", flag + "=1")
    with pytest.raises(ValueError, match=flag):
        await T3(Session(demo)).download(name, 1, print)


@pytest.mark.parametrize("growth", [True, False])
async def test_log_change_mid_transfer(growth):
    demo = Demo()
    name = "meas.old"
    demo.logs = {name: b"A" * 384}

    def rotate(n):
        if n == 192:
            # Replacement has the same first chunk and overall length.
            demo.logs[name] = b"A" * 384 + b"B" if growth else b"A" * 96 + b"B" * 288

    with pytest.raises(ValueError, match="EOF" if growth else "Recording changed"):
        await T3(Session(demo)).download(name, 384, rotate)


async def test_empty_file_still_requires_eof():
    demo = Demo()
    demo.logs = {"events.old": b""}
    t3 = T3(Session(demo))
    assert await t3.download("events.old", 0, print) == b""
    reply = demo.reply
    demo.reply = lambda cmd: "0,0," if cmd.startswith("MMEM:DATA") else reply(cmd)
    with pytest.raises(ValueError, match="EOF"):
        await t3.download("events.old", 0, print)
