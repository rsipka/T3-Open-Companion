import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from companion.transport import MAX_REPLY_BYTES, RX, TX, Nordic, Session, Tcp, encode


@pytest.mark.parametrize(
    "bad", ["", "*RST", "*IDN?;*CLS", "MEAS?\n*RST", "A?\x7f", "A" * 256 + "?", "µ?"]
)
def test_console(bad):
    with pytest.raises(ValueError):
        encode(bad)


async def test_loopback():
    seen = []
    headers = b"MEAS:VOLT?," * 400 + b"FETCh?"

    async def gateway(reader, writer):
        try:
            for reply in [headers + b"\r\n", b"two\n"]:
                seen.append(await reader.readline())
                writer.write(reply[:1])
                await asyncio.sleep(0.01)
                writer.write(reply[1:])
                await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_server(gateway, "127.0.0.1", 0) as server:
        link = Tcp("127.0.0.1", server.sockets[0].getsockname()[1])
        await link.open()
        session = Session(link)
        assert await asyncio.gather(session.query("A?"), session.query("B?")) == [
            headers.decode(),
            "two",
        ]
        assert seen == [b"A?\n", b"B?\n"]
        with pytest.raises(ConnectionError):
            await session.query("C?")
        assert session.closed


async def test_nordic(monkeypatch):
    client = AsyncMock()
    factory = MagicMock(return_value=client)
    monkeypatch.setattr("companion.transport.BleakClient", factory)
    link = Nordic("demo")
    await link.open()
    client.start_notify.assert_awaited_once_with(TX, link.receive)
    session = Session(link)
    command = 'MMEM:DATA:HEX? "/log/meas.bin",0,96'
    task = asyncio.create_task(session.query(command))
    await asyncio.sleep(0)
    for chunk in (b"1,", b"1,FF\r", b"\n"):
        link.receive(None, chunk)
    assert await task == "1,1,FF"
    calls = client.write_gatt_char.await_args_list
    assert all(
        c.args[0] == RX and len(c.args[1]) <= 20 and not c.kwargs["response"]
        for c in calls
    )
    assert b"".join(c.args[1] for c in calls) == encode(command)
    headers = b"MEAS:VOLT?," * 400 + b"FETCh?"
    task = asyncio.create_task(session.query("SYST:HELP:HEADers?"))
    for offset in range(0, len(headers), 20):
        await asyncio.sleep(0)
        link.receive(None, headers[offset : offset + 20])
    link.receive(None, b"\n")
    assert await task == headers.decode()
    factory.call_args.kwargs["disconnected_callback"](None)
    with pytest.raises(ConnectionError):
        await session.query("*IDN?")


async def test_timeout_poisons_session():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    session = Session(link, timeout=0.01)
    with pytest.raises(TimeoutError):
        await session.query("A?")
    link.reader.feed_data(b"late\n")
    with pytest.raises(ConnectionError):
        await session.query("B?")
    link.close.assert_awaited_once()
    link.send.assert_awaited_once_with(b"A?\n")


async def test_set_readback():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    link.reader.feed_data(b"HERO\n\n")
    session = Session(link)
    assert await session.query("DISP:HOME?", write="DISP:HOME HERO") == "HERO"
    assert await session.query("Q?") == ""
    assert [c.args[0] for c in link.send.await_args_list] == [
        b"DISP:HOME HERO\n",
        b"DISP:HOME?\n",
        b"Q?\n",
    ]


@pytest.mark.parametrize("reply", [b"Port already in use\r\n", b"partial"])
async def test_busy_or_incomplete(reply):
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    link.reader.feed_data(reply)
    link.reader.feed_eof()
    with pytest.raises(ConnectionError):
        await Session(link).query("*IDN?")
    link.close.assert_awaited_once()


async def test_idle_connection_notices_eof_without_query():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    session = Session(link)
    session.check_connection()
    link.reader.feed_eof()
    with pytest.raises(ConnectionError):
        session.check_connection()
    link.send.assert_not_awaited()


async def test_guarded_write_excludes_interleaved_settings():
    from companion.demo import Demo

    link = Demo()
    session = Session(link)
    sent = []
    first = asyncio.Event()
    original = link.send

    async def send(data):
        sent.append(data.strip())
        first.set()
        await original(data)

    link.send = send
    status = "DATA:LOG:STAT?"

    def check(reply):
        assert "EVENTS=0" in reply

    clear = asyncio.create_task(session.guarded_write(status, "DATA:LOG:CLEAR", check))
    await first.wait()
    await session.query("DATA:LOG:EVEN?", write="DATA:LOG:EVEN 1")
    await clear
    assert sent == [
        b"DATA:LOG:STAT?",
        b"DATA:LOG:CLEAR",
        b"DATA:LOG:STAT?",
        b"DATA:LOG:EVEN 1",
        b"DATA:LOG:EVEN?",
    ]


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
async def test_reply_limit_and_recovery(ending):
    from companion.transport import ReplyReader

    link = AsyncMock()
    link.reader = ReplyReader()
    session = Session(link)
    full = b"A" * MAX_REPLY_BYTES
    for _ in range(3):
        link.reader.feed_data(full)
        link.reader.feed_data(ending)
        assert await session.query("Q?") == full.decode()
    link.reader.feed_data(full + b"B" + ending + b"stale\n")
    with pytest.raises(ConnectionError, match="exceeds"):
        await session.query("Q?")
    link.close.assert_awaited_once()
    with pytest.raises(ConnectionError, match="closed"):
        await session.query("Q?")


async def test_unterminated_reply_limit():
    from companion.transport import ReplyReader

    link = AsyncMock()
    link.reader = ReplyReader()
    link.reader.feed_data(b"A" * (MAX_REPLY_BYTES + 2))
    with pytest.raises(ConnectionError, match="exceeds"):
        await Session(link).query("Q?")
    link.close.assert_awaited_once()


async def test_idle_push_input_is_bounded():
    from companion.transport import ReplyReader

    reader = ReplyReader()
    for _ in range(40):
        reader.feed_data(b"X\n" * 2048)
    assert isinstance(reader.exception(), ConnectionError)


async def test_rediscover_only_selected_address(monkeypatch):
    from companion.transport import rediscover

    fresh = MagicMock(address="AA:BB")
    scan = AsyncMock(side_effect=[None, MagicMock(address="AA:CC"), fresh])
    monkeypatch.setattr("companion.transport.BleakScanner.find_device_by_address", scan)
    for _ in range(2):
        with pytest.raises(ConnectionError):
            await rediscover("aa:bb")
    assert await rediscover("aa:bb") is fresh
    scan.assert_awaited_with("aa:bb", timeout=5)


async def test_failed_write_diagnostic_and_no_replay():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    session = Session(link, timeout=0.01)
    with pytest.raises(TimeoutError):
        await session.query("SETTING?", write="SETTING 1")
    assert "SETTING? timed out" in session.failure
    assert "Write outcome unknown" in session.failure
    with pytest.raises(ConnectionError):
        await session.query("SETTING?")
    assert [call.args[0] for call in link.send.await_args_list] == [
        b"SETTING 1\n",
        b"SETTING?\n",
    ]


async def test_reboot_marks_session_terminal():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    link.reader.feed_data(b"ID\nOK\n")
    session = Session(link)
    await session.final_write("STATUS?", lambda _: None, "REBOOT", lambda _: None)
    assert session.terminal and session.closed


async def test_cancelled_close_waits_for_original_link_cleanup():
    link = AsyncMock()
    session = Session(link)
    started, finish = asyncio.Event(), asyncio.Event()

    async def close():
        started.set()
        await finish.wait()

    link.close.side_effect = close
    first = asyncio.create_task(session.close())
    await started.wait()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.create_task(session.close())
    await asyncio.sleep(0)
    assert not second.done()
    finish.set()
    await second
    link.close.assert_awaited_once()


@pytest.mark.parametrize(
    "limit, expected", [(None, 20), (20, 20), (100, 100), (240, 240), (512, 240)]
)
async def test_ota_characteristic_write_limit(monkeypatch, limit, expected):
    client = MagicMock()
    client.services.get_characteristic.return_value.max_write_without_response_size = (
        limit
    )
    client.write_gatt_char = AsyncMock()
    monkeypatch.setattr("companion.transport.BleakClient", lambda *a, **kw: client)
    link = Nordic("test")
    line = b'SYST:OTA:DATA 700000,"' + b"A" * 216 + b'"\n'
    await link.send_ota(line)
    writes = [c.args[1] for c in client.write_gatt_char.await_args_list]
    assert b"".join(writes) == line
    assert max(map(len, writes)) == expected
    client.write_gatt_char.reset_mock()
    await link.send(line)
    assert client.write_gatt_char.await_count == 12


async def test_ota_window_serialized_and_validated_before_first_write():
    link = AsyncMock()
    link.reader = asyncio.StreamReader()
    session = Session(link)
    lines = tuple(f'SYST:OTA:DATA {i},"YQ=="' for i in range(3))
    pos = "SYST:OTA:POS?"
    for command, batch in [
        (pos, lines + lines),
        (pos, (*lines[:2], "*RST")),
        ("Q?", lines),
    ]:
        with pytest.raises(ValueError):
            await session.query(command, write=batch)
    link.send.assert_not_awaited()
    sent = []

    async def send(data):
        sent.append(data)
        await asyncio.sleep(0)
        if b"?" in data:
            link.reader.feed_data(b"ok\n")

    link.send.side_effect = send
    await asyncio.gather(session.query(pos, write=lines), session.query("Q?"))
    assert sent == [encode(line, False) for line in lines] + [encode(pos), encode("Q?")]
