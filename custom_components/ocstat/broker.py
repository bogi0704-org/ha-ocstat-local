"""Check an MQTT broker the way a receiver will use it."""

from __future__ import annotations

import asyncio
from secrets import token_hex

TIMEOUT = 10


class BrokerError(Exception):
    """The broker cannot be reached."""


class BrokerAuthError(BrokerError):
    """The broker refused the login."""


def _field(value: str) -> bytes:
    data = value.encode()
    return len(data).to_bytes(2, "big") + data


def _connect_packet(username: str, password: str) -> bytes:
    """MQTT 3.1.1 CONNECT, clean session, keep-alive 30 s."""
    body = (
        _field("MQTT")
        + b"\x04\xc2\x00\x1e"
        + _field(f"ha-ocstat-{token_hex(4)}")
        + _field(username)
        + _field(password)
    )
    length, encoded = len(body), b""
    while True:
        length, digit = divmod(length, 128)
        encoded += bytes([digit | (0x80 if length else 0)])
        if not length:
            return b"\x10" + encoded + body


async def check_broker(host: str, port: int, username: str, password: str) -> None:
    """Log in once and disconnect."""
    writer = None
    try:
        async with asyncio.timeout(TIMEOUT):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(_connect_packet(username, password))
            await writer.drain()
            reply = await reader.readexactly(4)
            if reply[0] != 0x20:
                raise BrokerError("not an MQTT broker")
            if reply[3] in (4, 5):
                raise BrokerAuthError("login refused")
            if reply[3]:
                raise BrokerError(f"connection refused, code {reply[3]}")
            writer.write(b"\xe0\x00")
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError, TimeoutError) as err:
        raise BrokerError(str(err) or type(err).__name__) from err
    finally:
        if writer:
            writer.close()
