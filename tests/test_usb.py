import asyncio
import os
from types import SimpleNamespace

import pytest

from companion import usb
from companion.t3 import T3
from companion.transport import Session


def test_scan_never_opens_and_excludes_maintenance(monkeypatch):
    entries = [
        SimpleNamespace(vid=v, pid=p) for v, p in (*usb.MAINTENANCE, (None, None))
    ]
    entries.append(
        SimpleNamespace(
            vid=1,
            pid=2,
            device="COM7",
            location="slot",
            serial_number="abc",
            description="Test bridge",
        )
    )
    monkeypatch.setattr(usb.list_ports, "comports", lambda: entries)
    monkeypatch.setattr(
        usb.serial, "Serial", lambda **kw: pytest.fail("Port opened during scan")
    )
    ((_, selection),) = usb.candidates()
    assert selection == usb.Port("COM7", 1, 2, "abc", "slot")


async def test_stale_selection(monkeypatch):
    link = usb.UsbSerial(usb.Port("COM7", 1, 2, "a", None))
    monkeypatch.setattr(
        usb, "candidates", lambda: [("other", usb.Port("COM7", 1, 2, "b", None))]
    )
    with pytest.raises(ValueError, match="changed"):
        await link.open()
    await link.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX virtual serial port")
async def test_serial_round_trip(monkeypatch):
    master, slave = os.openpty()
    port = usb.Port(os.ttyname(slave), 1, 2, "demo", None)
    monkeypatch.setattr(usb, "candidates", lambda: [("test", port)])
    link = usb.UsbSerial(port)
    session = Session(link, timeout=1)
    meter = T3(session)
    os.set_blocking(master, False)

    async def exchange(cmd, reply):
        request = b""
        async with asyncio.timeout(2):
            while not request.endswith(b"\n"):
                try:
                    request += os.read(master, 256)
                except BlockingIOError:
                    await asyncio.sleep(0.005)
        assert request == cmd
        os.write(master, reply[:5])
        await asyncio.sleep(0.03)
        os.write(master, reply[5:] + b"\r\n")

    try:
        await link.open()

        async def handshake():
            await exchange(b"*IDN?\n", b"ATORCH,T3,USB-DEMO,1")
            await exchange(b"SYST:HELP:HEADers?\n", b"*IDN?,FETCh?")

        identity, _ = await asyncio.gather(meter.identify(), handshake())
        assert "USB-DEMO" in identity
        headers = b"MEAS:VOLT?," * 388 + b"FETCh?"
        assert len(headers) > 4096
        result, _ = await asyncio.gather(
            session.query("SYST:HELP:HEADers?"),
            exchange(b"SYST:HELP:HEADers?\n", headers),
        )
        assert result.encode() == headers
        cycle, _ = await asyncio.gather(
            meter.read_cycle(set(), set(), {}),
            exchange(b"FETCh?\n", b"5,-1,5,0,0,0,0,23"),
        )
        assert cycle.sample.amps == -1
        session.timeout = 0.06
        with pytest.raises(TimeoutError):
            await session.query("*IDN?")
        assert session.closed and not link.port.is_open
    finally:
        await session.close()
        os.close(master)
        os.close(slave)
