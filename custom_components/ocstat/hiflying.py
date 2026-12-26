"""Client for the UDP configuration channel of Hi-Flying Wi-Fi modules (HF-LPT230).

Handshake: search text -> "<ip>,<mac>,<model>", then "+ok", then AT commands. The
channel has no login and no request ids, so late replies are drained before each
command, and every value written is read back.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Self

PORT = 48899
SEARCH = b"HF-A11ASSISTHREAD"

REPLY_TIMEOUT = 2.0
QUIET_TIME = 0.7
SETTLE_TIME = 0.3
DISCOVERY_TIME = 3.0


class HiFlyingError(Exception):
    """The module did not answer, or did not do what it was told."""


@dataclass(frozen=True)
class Module:
    """A module that answered a search."""

    ip: str
    mac: str
    model: str


def parse_module(data: bytes, ip: str) -> Module | None:
    """Parse a search reply. The sender address is used, not the one in the text."""
    parts = data.decode("ascii", "replace").strip().split(",")
    if len(parts) < 2 or not re.fullmatch(r"[0-9A-Fa-f]{12}", parts[1].strip()):
        return None
    return Module(ip, parts[1].strip().upper(), parts[2].strip() if len(parts) > 2 else "")


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.queue: asyncio.Queue[tuple[bytes, str]] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.queue.put_nowait((data, addr[0]))

    def error_received(self, exc: Exception) -> None:
        """Ignore ICMP errors, a missing reply is handled as a timeout."""


async def discover(targets: Iterable[str]) -> dict[str, Module]:
    """Search for modules on broadcast or single addresses, keyed by MAC."""
    transport, protocol = await asyncio.get_running_loop().create_datagram_endpoint(
        _Protocol, local_addr=("0.0.0.0", 0), allow_broadcast=True
    )
    found: dict[str, Module] = {}
    targets = list(targets)
    try:
        for _ in range(2):  # UDP: send twice
            for target in targets:
                transport.sendto(SEARCH, (target, PORT))
            try:
                async with asyncio.timeout(DISCOVERY_TIME / 2):
                    while True:
                        data, ip = await protocol.queue.get()
                        if module := parse_module(data, ip):
                            found[module.mac] = module
            except TimeoutError:
                pass
    except OSError as err:
        raise HiFlyingError(f"search failed: {err}") from err
    finally:
        transport.close()
    return found


class HiFlyingClient:
    """One configuration session with a module. Use as an async context manager."""

    def __init__(self, ip: str, mac: str | None = None) -> None:
        """Pass the MAC to refuse another module that now has this address."""
        self._ip = ip
        self._mac = mac
        self._transport: asyncio.DatagramTransport | None = None
        self._protocol = _Protocol()
        self._rebooted = False

    async def __aenter__(self) -> Self:
        try:
            self._transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: self._protocol, remote_addr=(self._ip, PORT)
            )
        except OSError as err:
            raise HiFlyingError(f"{self._ip}: {err}") from err
        try:
            for _ in range(3):
                if await self._open():
                    return self
            raise HiFlyingError(f"{self._ip}: no answer")
        except BaseException:
            self._transport.close()
            raise

    async def _open(self) -> bool:
        """Enter command mode. Return false without an answer."""
        assert self._transport
        reply = await self._exchange(SEARCH)
        if (module := parse_module(reply, self._ip)) is None:
            return False
        if self._mac and module.mac != self._mac:
            raise HiFlyingError(f"{self._ip}: is {module.mac}, not {self._mac}")
        self._transport.sendto(b"+ok")
        await asyncio.sleep(SETTLE_TIME)
        return True

    async def __aexit__(self, *_: object) -> None:
        assert self._transport
        if not self._rebooted:
            self._transport.sendto(b"AT+Q\r")  # leave command mode
        self._transport.close()

    async def _exchange(self, payload: bytes) -> bytes:
        """Send, and collect datagrams until the module is quiet."""
        assert self._transport
        queue = self._protocol.queue
        while not queue.empty():
            queue.get_nowait()
        self._transport.sendto(payload)
        reply = b""
        wait = REPLY_TIMEOUT
        while True:
            try:
                async with asyncio.timeout(wait):
                    reply += (await queue.get())[0]
            except TimeoutError:
                return reply
            wait = QUIET_TIME

    async def get(self, name: str) -> str:
        """Read a value. Error texts name the setting, never its value."""
        assert self._transport
        for _ in range(3):
            for _ in range(2):
                reply = await self._exchange(f"AT+{name}\r".encode())
                if match := re.match(rb"\s*\+ok=([^\r\n]*)", reply):
                    return match[1].decode("ascii", "replace").strip()
            # "+ok" is not acknowledged. If it was lost, the module ignores all commands,
            # so start the session again instead of only repeating the command.
            self._transport.sendto(b"AT+Q\r")
            await asyncio.sleep(SETTLE_TIME)
            await self._open()
        raise HiFlyingError(f"{self._ip}: no valid answer to {name}")

    async def set(self, name: str, value: str) -> None:
        """Write a value and read it back. A lost datagram is sent again."""
        for _ in range(2):
            await self._exchange(f"AT+{name}={value}\r".encode())
            if await self.get(name) == value:
                return
        raise HiFlyingError(f"{self._ip}: {name} was not accepted")

    async def reboot(self) -> None:
        """Restart the module, which applies the main connection settings."""
        await self._exchange(b"AT+Z\r")
        self._rebooted = True
