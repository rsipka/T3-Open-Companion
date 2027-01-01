import asyncio
import binascii
import io
import lzma
import struct
import wave
import zlib
from unittest.mock import AsyncMock

import pytest

from companion import calibration as cal
from companion import capture
from companion import firmware as fw
from companion.demo import Demo
from companion.models import B50, T3_BOARD, XT369P
from companion.t3 import T3
from companion.transport import Session


def package(marker=b"ATORCH,T3,", **lzma_settings):
    raw = marker.ljust(64, b"\x00") + bytes(range(256)) * 4
    zipped = lzma.compress(
        raw,
        format=lzma.FORMAT_ALONE,
        filters=[{"id": lzma.FILTER_LZMA1, "dict_size": 32768} | lzma_settings],
    )
    header = struct.pack(
        "<4sHHIIIIIHH8s20s",
        b"T3O1",
        1,
        2,
        0,
        len(zipped),
        len(raw),
        zlib.crc32(zipped),
        zlib.crc32(raw),
        binascii.crc_hqx(raw, 0),
        0,
        b"AC707N",
        bytes(20),
    )
    return header + struct.pack("<I", zlib.crc32(header)) + zipped


@pytest.mark.parametrize("index", [0, 10, 32, 63, 70, -1])
def test_bad_package(index):
    raw = bytearray(package())
    raw[index] ^= 1
    with pytest.raises(ValueError):
        fw.inspect_image(bytes(raw))


@pytest.mark.parametrize(
    "settings",
    [
        {"lc": 3, "lp": 0, "pb": 2},
        {"lc": 2, "lp": 1, "pb": 1},
        {"lc": 0, "lp": 3, "pb": 4},
        {"dict_size": 4096},
    ],
)
@pytest.mark.parametrize("board", [T3_BOARD, XT369P, B50])
def test_supported_compression(settings, board):
    raw = package(board.marker, **settings)
    if settings == {"lc": 2, "lp": 1, "pb": 1}:
        assert raw[64:69] == bytes.fromhex("3800800000")
    assert fw.inspect_image(raw).model == board.name


@pytest.mark.parametrize(
    "settings",
    [{"dict_size": 65536}, {"lc": 4}, {"lc": 3, "lp": 1}, {"lp": 4, "lc": 0}],
)
def test_unsupported_compression(settings):
    raw = package(**settings)
    with pytest.raises(ValueError):
        fw.inspect_image(raw)


def test_lzma_decoder_limits():
    def valid(props=0x38, dictionary=32768, declared=64):
        return fw.supported_lzma(struct.pack("<BIQ", props, dictionary, declared), 64)

    assert valid() and valid(0x5D) and valid(dictionary=0)
    assert not valid(225)
    assert not valid(dictionary=32769)
    assert not valid(declared=65)
    assert not fw.supported_lzma(bytes(12), 64)


@pytest.mark.parametrize("board", [T3_BOARD, XT369P, B50])
async def test_update_simulator(board):
    demo = Demo(board)
    files = demo.logs.copy()
    session = Session(demo)
    image = fw.inspect_image(package(board.marker))
    with pytest.raises(ValueError):
        await fw.install(session, image)
    await fw.stage(session.query, image, lambda *_: None, asyncio.Event())
    assert demo.logs == files and demo.client.stage == image.raw
    assert await fw.verify(session.query, image)
    assert not demo.client.installed
    await fw.install(session, image)
    assert demo.client.installed and session.closed and demo.logs == files


@pytest.mark.parametrize("feature", ["arm", "diag", "logs", "position", "crc", "busy"])
async def test_ota_interlocks(feature):
    demo = Demo()
    demo.send = AsyncMock(wraps=demo.send)
    session = Session(demo)
    original = demo.reply

    def changed(cmd):
        if cmd == fw.STATUS and feature == "arm":
            return "0,0,0,0,0,0"
        if feature == "diag" and cmd == "SYST:DIAG?":
            return "1"
        if cmd == "SYST:OTA:POS?" and demo.client.stage:
            if feature == "position":
                return "1,0,1,0,1"
            if feature == "crc":
                return f"1,{len(demo.client.stage)},{demo.client.total},0,0"
        return original(cmd)

    demo.reply = changed
    demo.active = feature == "logs"
    if feature == "busy":
        demo.client.ota = 1
    with pytest.raises(ValueError):
        await fw.stage(
            session.query, fw.inspect_image(package()), lambda *_: None, asyncio.Event()
        )
    sent = [c.args[0] for c in demo.send.await_args_list]
    assert b"SYST:OTA:COMM\n" not in sent
    if feature not in ("position", "crc"):
        assert not any(b"OTA:BEG" in msg for msg in sent)


async def test_calibration():
    demo = Demo()
    query = Session(demo).query
    for cmd in [
        cal.CURRENT,
        cal.TARE,
        cal.TARE + ":CLE",
        cal.PRESSURE,
        cal.IMU,
        cal.RIPPLE,
        "CAL:STOR",
        cal.IMU + ":CLE",
        "CAL:LOAD",
    ]:
        before = await cal.snapshot(query, cmd)
        values = {cal.IMU: (1, 0, 0, 1, 1, 1), cal.RIPPLE: (1, 2, 0, 0)}.get(cmd, ())
        await cal.apply(query, cmd, before, values)
    assert (await query("SENS:ACC:CAL?")).startswith("1.00,")
    with pytest.raises(ValueError, match="changed"):
        await cal.apply(query, cal.IMU, "stale", values)
    with pytest.raises(ValueError):
        cal.coefficients(cal.RIPPLE, (99, 0, 0, 0))


@pytest.mark.parametrize(
    "codec,mode", [("ADPCM", "ONESHOT"), ("PCM16", "ONESHOT"), ("ADPCM", "STREAM")]
)
async def test_audio(codec, mode):
    demo = Demo()
    demo.settings["SENS:MIC:STATE"] = "1"
    stop = asyncio.Event()

    def progress(text):
        if mode == "STREAM" and "Received" in text:
            stop.set()

    async with asyncio.timeout(4):
        data = await capture.record(
            T3(Session(demo)), 16000, codec, 500, mode, stop, progress
        )
    with wave.open(io.BytesIO(data)) as file:
        assert file.getframerate() == 16000 and file.getsampwidth() == 2
        if mode == "ONESHOT":
            assert file.getnframes() == 8000
        assert file.getnframes() > 0 and file.getnchannels() == 1
    assert not demo.client.callback


def test_audio_bounds():
    with pytest.raises(ValueError):
        capture.check_size(48000, "PCM16", 1000, "ONESHOT")
    with pytest.raises(ValueError):
        capture.check_size(32000, "ADPCM", 1000, "STREAM")
    assert capture.decode(b"\0\0\0\0\x17") == struct.pack("<3h", 0, 11, 17)


def packet(flags, seq=0):
    data = struct.pack("<4sHBBHH", b"T3A1", seq, 1, flags, 16000, 4)
    body = bytes(4)
    return data + struct.pack("<H", binascii.crc_hqx(data + body, 65535)) + body


@pytest.mark.parametrize(
    "bad",
    [
        packet(1)[:-1],
        packet(1)[:-1] + b"!",
        packet(9),
        packet(1, 2),
        packet(0),
        packet(5),
    ],
)
def test_bad_packets(bad):
    with pytest.raises(ValueError):
        capture.Recording(16000, "PCM16").feed(bad)


async def test_unarmed_audio_cannot_start():
    demo = Demo()
    demo.send = AsyncMock(wraps=demo.send)
    with pytest.raises(ValueError, match="microphone"):
        await capture.record(
            T3(Session(demo)),
            16000,
            "ADPCM",
            500,
            "ONESHOT",
            asyncio.Event(),
            lambda *_: None,
        )
    assert all(b"?" in call.args[0] for call in demo.send.await_args_list)
    assert demo.client.callback is None


async def test_abort_before_stage_leaves_flash_untouched():
    demo = Demo()
    cancel = asyncio.Event()
    cancel.set()
    with pytest.raises(ValueError, match="cancelled"):
        await fw.stage(
            Session(demo).query, fw.inspect_image(package()), lambda *_: None, cancel
        )
    assert demo.client.ota == 0


async def test_final_arm_change_prevents_commit():
    demo = Demo()
    session = Session(demo)
    image = fw.inspect_image(package())
    await fw.stage(session.query, image, lambda *_: None, asyncio.Event())
    await fw.verify(session.query, image)
    original = session.final_write

    async def disarm(*args):
        reply = demo.reply
        demo.reply = lambda cmd: (
            reply(cmd).replace("2,1,", "2,0,", 1) if cmd == fw.STATUS else reply(cmd)
        )
        await original(*args)

    session.final_write = disarm
    with pytest.raises(ValueError, match="state changed"):
        await fw.install(session, image)
    assert not demo.client.installed


async def test_diagnostics_query_only():
    demo = Demo()
    session = Session(demo)
    for command in cal.DIAGNOSTICS.values():
        assert command.split()[0].endswith("?")
        assert await session.query(command)
    assert demo.client.ota == 0 and not demo.client.installed


@pytest.mark.parametrize(
    "marker",
    [
        b"",
        b"ATORCH,B50,ATORCH,XT369P,",
        b"ATORCH,T3,\0B50_BLE\0",
        b"ATORCH,T3,ATORCH,XT369P,",
        b"ATORCH,T3,\0XT369P_BLE\0",
        b"\0T3_BLE\0",
    ],
)
def test_ambiguous_or_unknown_target(marker):
    with pytest.raises(ValueError, match="target"):
        fw.inspect_image(package(marker))


@pytest.mark.parametrize(
    "board,wrong",
    [
        (T3_BOARD, XT369P),
        (XT369P, T3_BOARD),
        (B50, T3_BOARD),
        (B50, XT369P),
        (XT369P, B50),
        (T3_BOARD, B50),
    ],
)
async def test_cross_flash_rejected_before_write(board, wrong):
    demo = Demo(board)
    demo.send = AsyncMock(wraps=demo.send)
    session = Session(demo)
    image = fw.inspect_image(package(wrong.marker))
    with pytest.raises(ValueError, match="cannot be used"):
        await fw.stage(session.query, image, lambda *_: None, asyncio.Event())
    with pytest.raises(ValueError, match="cannot be used"):
        await fw.verify(session.query, image)
    with pytest.raises(ValueError, match="cannot be used"):
        await fw.install(session, image)
    assert all(call.args[0] == b"*IDN?\n" for call in demo.send.await_args_list)


async def test_board_changed_before_commit():
    demo = Demo()
    session = Session(demo)
    image = fw.inspect_image(package())
    await fw.stage(session.query, image, lambda *_: None, asyncio.Event())
    original = session.final_write

    async def switch(*args):
        demo.board = XT369P
        await original(*args)

    session.final_write = switch
    with pytest.raises(ValueError, match="cannot be used"):
        await fw.install(session, image)
    assert not demo.client.installed


@pytest.mark.parametrize("change", ["duration", "mode", "cancel"])
async def test_audio_rechecks_after_subscribing(change):
    demo = Demo()
    demo.settings["SENS:MIC:STATE"] = "1"
    stop = asyncio.Event()
    subscribe = demo.client.start_notify

    async def changed(*args):
        await subscribe(*args)
        if change == "duration":
            demo.client.config["AUD:CAP:DUR"] = "15000"
        elif change == "mode":
            demo.client.config["AUD:CAP:MODE"] = "STREAM"
        else:
            stop.set()

    demo.client.start_notify = changed
    with pytest.raises(ValueError, match="changed|cancelled"):
        await capture.record(
            T3(Session(demo)), 16000, "ADPCM", 500, "ONESHOT", stop, lambda *_: None
        )
    assert demo.client.audio_task is None and demo.client.callback is None


@pytest.mark.parametrize("field", [7, 8])
async def test_audio_rejects_bad_final_counters(field):
    demo = Demo()
    demo.settings["SENS:MIC:STATE"] = "1"
    reply = demo.reply

    def corrupt(cmd):
        line = reply(cmd)
        if cmd == capture.STATUS and demo.client.samples and line.startswith("IDLE,"):
            fields = line.split(",")
            fields[field] = "1"
            return ",".join(fields)
        return line

    demo.reply = corrupt
    with pytest.raises(ValueError, match="dropped samples"):
        await capture.record(
            T3(Session(demo)),
            16000,
            "ADPCM",
            500,
            "ONESHOT",
            asyncio.Event(),
            lambda *_: None,
        )
    assert demo.client.callback is None


@pytest.mark.parametrize("late", [False, True])
async def test_audio_never_starts_or_stops_device_logger(late):
    demo = Demo()
    demo.settings["SENS:MIC:STATE"] = "1"
    demo.active = not late
    meter = T3(Session(demo))
    subscribe = demo.client.start_notify

    async def activate(*args):
        await subscribe(*args)
        demo.active = True

    demo.client.start_notify = activate
    demo.send = AsyncMock(wraps=demo.send)
    with pytest.raises(ValueError, match="Device logging is active"):
        await capture.record(
            meter, 16000, "ADPCM", 500, "ONESHOT", asyncio.Event(), lambda *_: None
        )
    assert demo.active and demo.client.callback is None
    sent = [call.args[0].strip() for call in demo.send.await_args_list]
    assert b"AUD:CAP:START" not in sent and b"DATA:LOG:STOP" not in sent
    if not late:
        assert sent == [b"DATA:LOG:STAT?"]
    assert not meter.acquisition.locked()


async def test_poll_waits_for_stream_and_resumes_after_cancel():
    demo = Demo()
    demo.settings["SENS:MIC:STATE"] = "1"
    meter = T3(Session(demo))
    paused = asyncio.Event()
    stop = asyncio.Event()
    task = asyncio.create_task(
        capture.record(
            meter, 16000, "ADPCM", 500, "ONESHOT", stop, lambda *_: None, paused.set
        )
    )
    async with asyncio.timeout(4):
        await paused.wait()
        pending = asyncio.create_task(meter.read_cycle(set(), {"pressure_hpa"}, {}))
        while demo.client.state != "REC":
            await asyncio.sleep(0.01)
        assert not pending.done()
        stop.set()
        with pytest.raises(ValueError, match="cancelled"):
            await task
        assert (await pending).sample.amps < 0
        assert demo.client.callback is None


@pytest.mark.parametrize("conservative, stride", [(False, 486), (True, 162)])
async def test_stage_confirms_complete_windows_and_tail(conservative, stride):
    demo = Demo()
    demo.send = AsyncMock(wraps=demo.send)
    session = Session(demo)
    image = fw.inspect_image(package())._replace(raw=bytes(range(256)) * 4)
    progress = []
    await fw.stage(
        session.query,
        image,
        lambda n, total: progress.append((n, total)),
        asyncio.Event(),
        conservative=conservative,
    )
    assert demo.client.stage == image.raw
    assert progress == [(n, 1024) for n in range(stride, 1024, stride)] + [(1024, 1024)]
    sent = [call.args[0] for call in demo.send.await_args_list]
    assert sent.count(b"SYST:OTA:POS?\n") == 1 + len(progress)
    assert all(len(line) <= 240 for line in sent)
    assert not demo.client.installed


@pytest.mark.parametrize("failure", ["cancel", "crc", "link"])
async def test_ota_window_failure_never_replays_or_advances(failure):
    demo = Demo()
    session = Session(demo)
    image = fw.inspect_image(package())._replace(raw=b"A" * 1024)
    cancel = asyncio.Event()
    offsets, confirmed = [], []
    original = demo.send

    async def send(data):
        if data.startswith(b"SYST:OTA:DATA "):
            offsets.append(int(data.split()[1].split(b",")[0]))
            if failure == "link" and len(offsets) == 2:
                raise ConnectionError("lost")
            if failure == "cancel":
                cancel.set()
        if failure == "crc" and data == b"SYST:OTA:POS?\n" and offsets:
            demo.reader.feed_data(b"1,486,1024,0,0\n")
            return
        await original(data)

    demo.send = send
    with pytest.raises((ValueError, ConnectionError), match="lost|mismatch|stopped"):
        await fw.stage(session.query, image, lambda n, _: confirmed.append(n), cancel)
    assert offsets == ([0, 162] if failure == "link" else [0, 162, 324])
    assert confirmed == ([486] if failure == "cancel" else [])
    assert session.closed == (failure == "link")
    assert not demo.client.installed
