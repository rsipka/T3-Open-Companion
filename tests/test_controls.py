from unittest.mock import AsyncMock

import pytest

from companion.demo import Demo
from companion.settings import DIRECTION, REMOTE, SCREEN, THEME
from companion.t3 import T3, advertised
from companion.transport import Session


async def test_old_firmware_skips_unlisted_options():
    session = AsyncMock()
    session.query.side_effect = [
        "ATORCH,T3,123,0.6.1",
        "SYSTem:LOCK[:STATe],SYSTem:LOCK[:STATe]?,SYSTem:LOCK:REASon?,DISP:FONT?",
        "1",
        "AUD_CAP",
    ]
    meter = T3(session)
    await meter.identify()
    for key in (SCREEN, THEME, "DISP:UNIT", "DISP:FONT", DIRECTION):
        with pytest.raises(ValueError):
            await meter.setting(key)
    with pytest.raises(ValueError):
        await meter.setting("DISP:HOME", "BIG")
    assert await meter.diagnostics() == {}
    assert session.query.await_count == 2
    assert await meter.setting(REMOTE) == "0"
    assert meter.lock_reason == "AUD_CAP"


async def test_screen_lock_is_independent():
    demo = Demo()
    meter = T3(Session(demo))
    await meter.identify()
    assert await meter.setting(SCREEN, "1") == "1"
    assert await meter.setting(REMOTE) == "0"
    assert meter.lock_reason == "LOCAL"
    with pytest.raises(ValueError, match="LOCAL"):
        await meter.setting(REMOTE, "1")
    assert await meter.setting(SCREEN, "0") == "0"
    assert await meter.setting(REMOTE, "1") == "1"
    assert await meter.setting(SCREEN) == "0"
    assert meter.lock_reason == "REMOTE"
    assert await meter.setting(REMOTE, "0") == "0"


async def test_new_controls():
    demo = Demo()
    meter = T3(Session(demo))
    await meter.identify()
    assert await meter.setting(DIRECTION) == "AUTO"
    for key, value in (
        (THEME, "VIOLET"),
        ("DISP:FONT", "SMOOTH"),
        ("DISP:UNIT", "0"),
        ("DISP:HOME", "BIG"),
        (DIRECTION, "NORMAL"),
        (DIRECTION, "REVERSED"),
        (DIRECTION, "AUTO"),
    ):
        assert await meter.setting(key, value) == value
        assert await meter.setting(key) == value
    assert len(await meter.diagnostics()) == 2


async def test_catalogue_revalidated_before_write():
    session = AsyncMock()
    meter = T3(session)
    meter.commands = advertised(":DISP:THEM,DISPlay:THEMe?,DISP:THEM:CAT?")
    session.query.side_effect = ["BLUE,GREEN", "BLUE", "BLUE,GREEN;*RST", "BLUE"]
    assert await meter.setting(THEME) == "BLUE"
    assert meter.choices(THEME) == ("BLUE", "GREEN")
    for _ in range(2):
        with pytest.raises(ValueError):
            await meter.setting(THEME, "GREEN")
    assert not any(c.kwargs.get("write") for c in session.query.await_args_list)


@pytest.mark.parametrize(
    "data", ["2,5;12,-34", "1,0;12,-34", "1,5;nan,-34", "1,5;12,0;12,1", "0,0"]
)
async def test_bad_trace_window(data):
    session = AsyncMock()
    meter = T3(session)
    with pytest.raises(ValueError):
        await meter.trace_window(0)
    session.query.assert_not_awaited()
    meter.commands = advertised("TRAC:STAT?,TRACe:DATA?")
    session.query.side_effect = ["5,5000,100,50", data]
    with pytest.raises(ValueError):
        await meter.trace_window(0)
