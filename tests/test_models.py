from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from companion import transport
from companion.demo import Demo
from companion.models import XT369P, identify_model
from companion.t3 import T3, snapshot

XT_REPLY = "5.123456,-0.125,0.64,1,2,9.91E37,9.91E37,25.1"


@pytest.mark.parametrize(
    "line", ["ATORCH,XT369,s,v", "OTHER,T3,s,v", "ATORCH,T3,,v", "ATORCH,XT369P,s"]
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


async def test_xt_cycle():
    meter = T3(transport.Session(Demo(XT369P)))
    assert (await meter.identify()).startswith("ATORCH,XT369P,")
    assert await meter.setting("SENS:CURR:DEAD") == "2.00"
    cycle = await meter.read_cycle(set(), set(), {})
    assert not cycle.failures
    assert cycle.sample.amps < 0 and cycle.sample.dp_volts is None


async def test_scan_by_name_and_service(monkeypatch):
    adverts = {}
    for name in ("T3_MTR", "XT_MTR", "bridge", "unrelated"):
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
        "bridge",
    ]
