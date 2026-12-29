from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from companion import management as api

STOPPED = "ACTIVE=0,INT_MS=1000,MODE=CIRC,RECS=0,BYTES=0,DROPS=0,EVENTS=0"


def test_recording_csv():
    assert api.crc8(b"123456789") == 244

    def record(flags):
        raw = api.RECORD.pack(1234, 5000000, -250000, 1250000, -21, flags, 0)[:-1]
        return raw + bytes([api.crc8(raw)])

    lines = api.recording_csv(record(7) + record(0)).splitlines()
    assert lines[1:] == [b"1234,1,5.000000,-0.250000,1.250000,-2.1,7", b"1234,0,,,,,0"]
    with pytest.raises(ValueError, match="CRC"):
        api.recording_csv(record(7) + b"X" + record(0)[1:])
    with pytest.raises(ValueError, match="Incomplete"):
        api.recording_csv(record(7)[:-1])


def test_events():
    assert api.parse_event("EMPTY") is None
    assert api.parse_event("45,0,6,SYS,LOG_START,-1,0") == (
        45,
        0,
        6,
        "SYS",
        "LOG_START",
        -1,
        0,
    )
    assert api.event_counts("2,1") == (2, 1)
    with pytest.raises(ValueError):
        api.event_counts("-1,1")
    with pytest.raises(ValueError):
        api.parse_event("45,0,9,SYS,LOG_START,-1,0")


async def test_clock(monkeypatch):
    monkeypatch.setattr(api.time, "time_ns", lambda: 1700000000123000000)
    query = AsyncMock(side_effect=["1700000000.123", "1"])
    assert await api.sync_clock(query) == 1700000000123
    assert (
        query.await_args_list[0].kwargs["write"]() == "SYST:TIME:EPOCH 1700000000.123"
    )
    for replies in [["0.000"], ["1700000000.123", "0"], ["bad"]]:
        with pytest.raises(ValueError):
            await api.sync_clock(AsyncMock(side_effect=replies))


async def test_logger():
    query = AsyncMock(return_value=STOPPED)
    assert not (await api.set_logging(query, False)).active
    query.assert_awaited_once_with("DATA:LOG:STAT?")
    with pytest.raises(ValueError, match="not verified"):
        await api.set_logging(query, True)
    with pytest.raises(ValueError):
        api.Logger.parse(STOPPED + ",ACTIVE=1")


@pytest.mark.parametrize(
    "status",
    [
        STOPPED.replace("ACTIVE=0", "ACTIVE=1"),
        STOPPED.replace("EVENTS=0", "EVENTS=1"),
        STOPPED,
        "",
    ],
)
async def test_refuse_erase_on_active_or_changed_logs(status):
    meter = SimpleNamespace(
        query=AsyncMock(return_value=status),
        files=AsyncMock(return_value={"meas.bin": 48}),
    )
    with pytest.raises(ValueError):
        await api.clear_logs(meter, {"meas.bin": 24})
    assert all(not call.kwargs for call in meter.query.await_args_list)


async def test_changed_logger_settings_before_start():
    query = AsyncMock(return_value=STOPPED.replace("CIRC", "STOP"))
    with pytest.raises(ValueError, match="settings changed"):
        await api.set_logging(query, True, api.Logger.parse(STOPPED))
    query.assert_awaited_once_with("DATA:LOG:STAT?")


async def test_logger_started_during_erase_preflight():
    files = {"events.csv": 120}
    query = AsyncMock(side_effect=[STOPPED, STOPPED.replace("ACTIVE=0", "ACTIVE=1")])
    meter = SimpleNamespace(query=query, files=AsyncMock(return_value=files))
    with pytest.raises(ValueError, match="status changed"):
        await api.clear_logs(meter, files)
    assert all(not call.kwargs for call in query.await_args_list)
