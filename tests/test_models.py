from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from companion import transport
from companion.demo import Demo
from companion.models import B50, XT369P, identify_model
from companion.t3 import T3, snapshot

XT_REPLY = "5.123456,-0.125,0.64,1,2,9.91E37,9.91E37,25.1"


@pytest.mark.parametrize(
    "line",
    [
        "ATORCH,D5P,s,v",
        "ATORCH,B369,s,v",
        "ATORCH,B50_BLE,s,v",
        "ATORCH,XT369,s,v",
        "OTHER,T3,s,v",
        "ATORCH,T3,,v",
        "ATORCH,XT369P,s",
    ],
)
def test_bad_identity(line):
    with pytest.raises(ValueError):
        identify_model(line)


def test_xt_snapshot():
    sample = snapshot(XT_REPLY, XT369P)
    assert sample[:8] == (5.123456, -0.125, 0.64, 1, 2, None, None, 25.1)
    assert sample.csv_values()[5:7] == (None, None)
    with pytest.raises(ValueError):
        snapshot(XT_REPLY)
    for bad in (
        XT_REPLY.replace("9.91E37", "1", 1),
        XT_REPLY.replace("25.1", "9.91E37"),
        XT_REPLY.replace("-0.125", "nan"),
    ):
        with pytest.raises(ValueError):
            snapshot(bad, XT369P)


async def test_b50_cycle_and_controls():
    meter = T3(transport.Session(Demo(B50)))
    assert (await meter.identify()).startswith("ATORCH,B50,")
    assert meter.board == B50
    assert await meter.setting("SENS:CURR:DEAD") == "1.00"
    sample = (await meter.read_cycle(set(), set(), {})).sample
    assert sample.amps < 0 and sample.current_polarity == "OK"
    assert sample.csv_values()[5:7] == (None, None)
    assert await meter.setting("DISP:THEM", "BLACK") == "BLACK"
    assert await meter.setting("DISP:BRIG") == "50"
    assert await meter.setting("DISP:BRIG", "10") == "10"
    with pytest.raises(ValueError):
        await meter.setting("DISP:BRIG", "15")
    with pytest.raises(ValueError):
        await meter.setting("DISP:FONT")
    assert (await meter.trace_window(4999))[-1] == [(4999, 5008, -430)]


async def test_xt_cycle():
    meter = T3(transport.Session(Demo(XT369P)))
    assert (await meter.identify()).startswith("ATORCH,XT369P,")
    assert await meter.setting("SENS:CURR:DEAD") == "2.00"
    cycle = await meter.read_cycle(set(), set(), {})
    assert not cycle.failures
    assert cycle.sample.amps < 0 and cycle.sample.dp_volts is None


async def test_scan_by_name_and_service(monkeypatch):
    adverts = {}
    for name in ("T3_MTR", "XT_MTR", "B50_MTR", "bridge", "unrelated"):
        adverts[name] = (
            SimpleNamespace(address=name, name=name),
            SimpleNamespace(
                local_name=None,
                rssi=-50,
                service_uuids=[transport.SERVICE] if name == "bridge" else [],
            ),
        )
    monkeypatch.setattr(
        transport.BleakScanner, "discover", AsyncMock(return_value=adverts)
    )
    assert [dev.name for _, dev in await transport.discover()] == [
        "T3_MTR",
        "XT_MTR",
        "B50_MTR",
        "bridge",
    ]


async def test_live_polarity_tracks_changes_without_altering_sign():
    from companion.t3 import CSV_FIELDS

    session = AsyncMock()
    session.query.side_effect = [
        "ATORCH,T3,123,dev",
        "*IDN?,SENSe:CURRent:REVerse:BOARD?,FETCh?",
        "UNKNOWN,PENDING",
        "",
        "UNKNOWN,PENDING",
        "UNKNOWN,FALLBACK",
        "5,-1,5,0,0,0,0,21",
        "UNKNOWN,FALLBACK",
        "invalid",
        "5,-1,5,0,0,0,0,21",
        "invalid",
        "BMP280,OK",
        "5,-1,5,0,0,0,0,21",
        "BMP280,OK",
    ]
    meter = T3(session)
    await meter.identify()
    for expected in ("PENDING", "FALLBACK", "UNKNOWN", "OK"):
        sample = (await meter.read_cycle(set(), set(), {})).sample
        row = dict(zip(CSV_FIELDS, sample.csv_values(), strict=True))
        assert row["current_polarity"] == expected
        assert row["amps"] == (None if expected == "PENDING" else -1)
        assert sample.csv_values(0, 1, 2)[-1] is None
        assert session.query.await_args.args == ("SENS:CURR:REV:BOARD?",)


async def test_legacy_meter_never_receives_unknown_polarity_command():
    session = AsyncMock()
    session.query.side_effect = [
        "ATORCH,T3,123,0.6.1",
        "*IDN?,FETCh?,SENS:CURR:REV?",
        "5,-1,5,0,0,0,0,21",
    ]
    meter = T3(session)
    await meter.identify()
    sample = (await meter.read_cycle(set(), set(), {})).sample
    assert sample.amps == -1 and sample.current_polarity == "UNKNOWN"
    assert [call.args[0] for call in session.query.await_args_list] == [
        "*IDN?",
        "SYST:HELP:HEADers?",
        "FETCh?",
    ]


@pytest.mark.parametrize(
    "before,after,expected",
    [
        ("UNKNOWN,FALLBACK", "UNKNOWN,OK", "UNCERTAIN"),
        ("UNKNOWN,OK", "UNKNOWN,FALLBACK", "UNCERTAIN"),
        ("UNKNOWN,PENDING", "BMP280,OK", "UNCERTAIN"),
        ("BMP280,OK", "ENS220,OK", "UNCERTAIN"),
        ("", "UNKNOWN,OK", "UNKNOWN"),
        ("BMP280,OK", "invalid", "UNKNOWN"),
    ],
)
async def test_bracketed_polarity(monkeypatch, before, after, expected):
    from companion import t3

    clock = 0

    async def query(cmd):
        nonlocal clock
        clock += 1
        return next(replies)

    replies = iter([before, "5,-1,5,0,0,0,0,21", after, "1000.25"])
    monkeypatch.setattr(t3, "monotonic", lambda: clock)
    session = AsyncMock()
    session.query.side_effect = query
    meter = T3(session)
    meter.has_polarity = True
    cycle = await meter.read_cycle(set(), {"pressure_hpa"}, {})
    assert [c.args[0] for c in session.query.await_args_list] == [
        t3.POLARITY_QUERY,
        "FETCh?",
        t3.POLARITY_QUERY,
        "MEAS:PRES?",
    ]
    assert cycle.received == 2 and cycle.sample.offset("pressure_hpa") == 2
    for values in (cycle.sample.csv_values(), cycle.sample.csv_values(2, 1, 3)):
        row = dict(zip(t3.CSV_FIELDS, values, strict=True))
        assert row["amps"] == -1 and row["current_polarity"] == expected
