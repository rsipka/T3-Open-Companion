"""One LF-delimited request/reply stream per connection."""

import asyncio
import re
from contextlib import suppress

from bleak import BleakClient, BleakScanner

from .models import BOARDS

SERVICE, RX, TX = (f"6e40000{i}-b5a3-f393-e0a9-e50e24dcca9e" for i in range(1, 4))


async def discover():
    results = await BleakScanner.discover(timeout=5, return_adv=True)
    return [
        (
            f"{adv.local_name or dev.name or 'NUS'}   ·   {dev.address}   ·   {adv.rssi} dBm",
            dev,
        )
        for dev, adv in results.values()
        if SERVICE in adv.service_uuids
        or any(
            board.ble_name in (adv.local_name or dev.name or "").upper()
            for board in BOARDS.values()
        )
    ]


async def rediscover(address):
    # A previous scan's BlueZ object can disappear even with a stable address.
    device = await BleakScanner.find_device_by_address(address, timeout=5)
    if device is None or device.address.casefold() != address.casefold():
        raise ConnectionError(f"Meter {address} not seen during scan")
    return device


def encode(command, query=True):
    if not re.fullmatch(r"[ -~]{1,256}", command) or ";" in command:
        raise ValueError("Use one printable ASCII command, up to 256 characters.")
    if not command.strip() or command.split()[0].endswith("?") != query:
        raise ValueError("Enter a query such as *IDN?")
    return (command + "\n").encode("ascii")


# StreamReader counts bytes preceding LF, including an optional CR.
MAX_REPLY_BYTES = 64 * 1024
READER_LIMIT = MAX_REPLY_BYTES + 1
TOO_LONG = f"SCPI reply exceeds {MAX_REPLY_BYTES} bytes"


class ReplyReader(asyncio.StreamReader):
    """Bound unread data from push sources that cannot pause like TCP."""

    def __init__(self):
        super().__init__(limit=READER_LIMIT)
        self.pending = 0

    def feed_data(self, data):
        if self.exception():
            return
        if self.pending + len(data) > 2 * (READER_LIMIT + 1):
            self.set_exception(ConnectionError("Excess unread SCPI data"))
            return
        self.pending += len(data)
        super().feed_data(data)

    async def readline(self):
        line = await super().readline()
        self.pending -= len(line)
        return line


class Session:
    def __init__(self, link, timeout=5):
        self.link = link
        self.lock = asyncio.Lock()
        self.timeout = timeout
        self.closed = False
        self._closing = None
        self.terminal = False
        self.failure = None

    def check_connection(self):
        # A cycle with all queries paused still needs to notice EOF.
        if self.closed or self.link.reader.at_eof() or self.link.reader.exception():
            raise ConnectionError("Connection lost")

    async def close(self):
        # A failed query and the poller may both see the loss. Finish the
        # original teardown before opening another client for this address.
        if self._closing is None:
            self.closed = True
            self._closing = asyncio.create_task(self._close_link())
        await asyncio.shield(self._closing)

    async def _close_link(self):
        with suppress(Exception):
            await asyncio.wait_for(self.link.close(), 4)

    async def query(self, command, *, write=None, timeout=None):
        # Keep a setter and its verification together. Never replay a failed request.
        async with self.lock:
            return await self._exchange(command, write, timeout)

    async def guarded_write(self, command, write, check):
        """Keep final precondition, setter and readback on one locked stream."""
        async with self.lock:
            check(await self._exchange(command, None))
            return await self._exchange(command, write)

    async def final_write(self, status, check, command, check_identity):
        """One terminal command that reboots the instrument without replying."""
        async with self.lock:
            check_identity(await self._exchange("*IDN?", None))
            check(await self._exchange(status, None))
            self.terminal = True
            try:
                async with asyncio.timeout(self.timeout):
                    await self.link.send(encode(command, False))
            finally:
                await self.close()

    async def _exchange(self, command, write, timeout=None):
        payload = encode(command)
        if self.closed:
            raise ConnectionError("Session closed")
        command_to_send = write() if callable(write) else write
        # Only the OTA position check accepts multiple setters. Validate the
        # whole window before sending, under the same lock as its one reply.
        send = self.link.send
        if isinstance(command_to_send, tuple):
            if command != "SYST:OTA:POS?" or not 1 <= len(command_to_send) <= 3:
                raise ValueError("Invalid OTA window")
            setters = tuple(encode(line, False) for line in command_to_send)
            if any(
                len(line) > 240 or not line.startswith(b"SYST:OTA:DATA ")
                for line in setters
            ):
                raise ValueError("Invalid OTA data line")
            if isinstance(self.link, Nordic):
                send = self.link.send_ota
        else:
            setters = (
                () if command_to_send is None else (encode(command_to_send, False),)
            )
        try:
            async with asyncio.timeout(self.timeout if timeout is None else timeout):
                for setter in setters:
                    await send(setter)
                await self.link.send(payload)
                try:
                    line = await self.link.reader.readline()
                except ValueError as exc:
                    # StreamReader.readline converts LimitOverrunError to ValueError.
                    raise ConnectionError(TOO_LONG) from exc
                if not line.endswith(b"\n"):
                    raise ConnectionError("Connection lost during reply")
                content = line[:-1].removesuffix(b"\r")
                if len(content) > MAX_REPLY_BYTES:
                    raise ConnectionError(TOO_LONG)
                reply = content.decode("ascii")
                if reply == "Port already in use":
                    raise ConnectionError("Gateway is in use by another client")
                return reply
        except BaseException as exc:
            header = command.split()[0]
            self.failure = (
                f"{header} timed out after {self.timeout if timeout is None else timeout:g} s"
                if isinstance(exc, TimeoutError)
                else f"{header} • {str(exc) or type(exc).__name__}"
            )
            if setters:
                self.failure += " • Write outcome unknown. Read back before retrying."
            # After a timeout even a complete late line is unsafe to reuse.
            await self.close()
            raise


class Tcp:
    def __init__(self, host, port):
        self.host, self.port = host, port
        self.writer = None

    async def open(self):
        self.reader, self.writer = await asyncio.open_connection(
            self.host, self.port, limit=READER_LIMIT
        )

    async def send(self, data):
        self.writer.write(data)
        await self.writer.drain()

    async def close(self):
        if self.writer:
            self.writer.close()
            await self.writer.wait_closed()


class Nordic:
    def __init__(self, device):
        self.reader = ReplyReader()
        self.client = BleakClient(
            device, disconnected_callback=lambda _: self.reader.feed_eof()
        )

    async def open(self):
        await self.client.connect()
        await self.client.start_notify(TX, self.receive)

    def receive(self, _, data):
        if not self.reader.at_eof() and not self.reader.exception():
            self.reader.feed_data(data)

    async def send_ota(self, data):
        # The characteristic limit can increase after service discovery.
        rx = self.client.services.get_characteristic(RX)
        limit = getattr(rx, "max_write_without_response_size", None)
        size = min(limit, 240) if isinstance(limit, int) and limit > 0 else 20
        await self.send(data, size)

    async def send(self, data, size=20):
        for start in range(0, len(data), size):
            await self.client.write_gatt_char(
                RX, data[start : start + size], response=False
            )

    async def close(self):
        await self.client.disconnect()
