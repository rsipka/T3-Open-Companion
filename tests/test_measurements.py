from unittest.mock import AsyncMock

import pytest

from companion.demo import Demo
from companion.measurements import (
    BANDS,
    CHANNELS,
    FIELDS,
    GROUPS,
    acquire,
    parse,
    timestamp,
)
from companion.t3 import CSV_FIELDS, snapshot


def test_attitude_and_signed_axes():
    assert parse("MEAS:ORI?", "-88.2,9.91E37,2.4") == {
        "pitch_deg": -88.2,
        "roll_deg": None,
        "tilt_deg": 2.4,
    }
    assert parse("MEAS:VIB:ACC?", "-120,0,997,1004")["accel_x_mg"] == -120
    assert parse("MEAS:ORI:STATE?", "LEVEL,REL1")["reference"] == "REL1"


@pytest.mark.parametrize(
    ("cmd", "reply"),
    [
        ("MEAS:MIC:SPEC?", ",".join(["0"] * 31)),
        ("MEAS:MIC:SPEC?", ",".join(["105"] * 32)),
        ("MEAS:MIC:LEV?", "106"),
        ("MEAS:MIC:ZONE?", "UNKNOWN"),
        ("MEAS:ORI:STATE?", "LEVEL,REL2"),
        ("MEAS:VIB:ACC?", "1,2"),
        ("SENS:PEAK:VOLT:TIME?", "123,2"),
        ("SENS:SAMP:STATUS?", "CFG=10,REAL=11"),
        ("MEAS:PRES?", ""),
    ],
)
def test_bad_sensor_reply(cmd, reply):
    with pytest.raises(ValueError):
        parse(cmd, reply)


def test_device_clock():
    assert timestamp(0, 0) == "—"
    assert timestamp(8765, 0) == "8.765 s uptime"
    assert timestamp(1704067200123, 1) == "2024-01-01 00:00:00.123 UTC"


async def test_default_and_selective_polling():
    query = AsyncMock(return_value="1,2,3")
    assert await acquire(query, set(), {"volts", "amps"}) == ({}, [])
    query.assert_not_awaited()
    data, errors = await acquire(query, set(), {"roll_deg", "pitch_deg"})
    query.assert_awaited_once_with("MEAS:ORI?")
    assert not errors and data["roll_deg"] == 2


async def test_disabled_monitors():
    query = AsyncMock(side_effect=["0", "OFF"])
    data, failures = await acquire(query, {"Vibration", "Audio"}, set())
    assert len(failures) == 2 and data == {"zone": "OFF"}
    assert [c.args[0] for c in query.await_args_list] == [
        "SENS:VIB:STATE?",
        "MEAS:MIC:ZONE?",
    ]


async def test_pause_and_recover():
    errors = {}
    query = AsyncMock(side_effect=["", "", "", "992.12"])
    for _ in range(4):
        data, failures = await acquire(query, set(), {"pressure_hpa"}, errors)
        assert not data and failures
    assert query.await_count == 3
    errors.clear()
    assert await acquire(query, set(), {"pressure_hpa"}, errors) == (
        {"pressure_hpa": 992.12},
        [],
    )


async def test_full_snapshot():
    demo = Demo()
    demo.settings.update({"SENS:MIC:STATE": "1", "SENS:VIB:STATE": "1"})
    sample = snapshot(demo.reply("FETCH?"))
    query = AsyncMock(side_effect=demo.reply)
    data, errors = await acquire(query, set(GROUPS), set(CHANNELS))
    assert not errors and set(data) == set(FIELDS)
    assert all(c.args[0].endswith("?") for c in query.await_args_list)
    assert len({c.args[0] for c in query.await_args_list}) == query.await_count
    row = dict(zip(CSV_FIELDS, sample._replace(extra=data).csv_values(), strict=True))
    assert row["amps"] < 0 and row["actual_hz"] == 100
    assert len(BANDS) == 32 and all(0 <= row[k] <= 100 for k in BANDS)
    assert set(CHANNELS) <= set(row)
    assert len(set(CSV_FIELDS)) == len(CSV_FIELDS)


async def test_timing_by_reply(monkeypatch):
    from companion import t3

    clock = iter([10, 10.25, 10.75, 11])
    monkeypatch.setattr(t3, "monotonic", lambda: next(clock))
    session = AsyncMock()
    session.query.side_effect = ["", "1000.25", "-10,15,998,998", "-1,0,1"]
    cycle = await t3.T3(session).read_cycle(
        set(), {"pressure_hpa", "accel_x_mg", "tilt_deg"}, {}
    )
    row = dict(zip(CSV_FIELDS, cycle.sample.csv_values(), strict=True))
    assert cycle.received == 10 and row["volts"] is None
    assert row["pressure_hpa_offset_s"] == 0.25
    assert row["accel_x_mg_offset_s"] == row["accel_total_mg_offset_s"] == 0.75
    assert row["pitch_deg_offset_s"] == row["tilt_deg_offset_s"] == 1
    assert row["altitude_m_offset_s"] is None


async def test_transport_error_during_fault_propagates():
    from companion.t3 import T3

    session = AsyncMock()
    session.query.side_effect = ["", ConnectionError("link lost")]
    with pytest.raises(ConnectionError, match="link lost"):
        await T3(session).read_cycle(set(), {"pressure_hpa"}, {})


async def test_backoff_bounds_errors_and_keeps_sensor_timing(monkeypatch):
    from companion import t3

    now = 0.0
    monkeypatch.setattr(t3, "monotonic", lambda: now)
    attempts = []

    async def reply(cmd):
        nonlocal now
        if cmd == "FETCh?":
            attempts.append(now)
            return "invalid" if len(attempts) % 2 else ""
        assert cmd == "MEAS:PRES?"
        now += 0.125
        return "1010.50"

    session = AsyncMock()
    session.query.side_effect = reply
    meter = t3.T3(session)
    for when in (0, 1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 61, 62, 90, 600, 3600):
        now = when
        cycle = await meter.read_cycle(set(), {"pressure_hpa"}, {})
        assert cycle.sample.volts is None
        assert cycle.sample.reading("pressure_hpa") == 1010.50
        assert cycle.sample.offset("pressure_hpa") == 0.125
        assert cycle.received == when
    assert attempts == [0, 1, 2, 4, 8, 16, 32, 62]
    assert meter.electrical_paused
    meter.retry_electrical()
    assert not meter.electrical_paused
    await meter.read_cycle(set(), set(), {})
    assert len(attempts) == 9


async def test_backoff_recovers_and_resets(monkeypatch):
    from companion import t3

    now = 0
    monkeypatch.setattr(t3, "monotonic", lambda: now)
    session = AsyncMock()
    session.query.side_effect = [
        "",
        "",
        "",
        "5,-1,5,0,0,0,0,21",
        "",
        "5,-2,10,0,0,0,0,21",
    ]
    meter = t3.T3(session)
    for now in (0, 1, 2, 3):
        assert (await meter.read_cycle(set(), set(), {})).sample.amps is None
    assert session.query.await_count == 3
    now = 4
    assert (await meter.read_cycle(set(), set(), {})).sample.amps == -1
    assert (await meter.read_cycle(set(), set(), {})).sample.amps is None
    assert (await meter.read_cycle(set(), set(), {})).sample.amps == -2
