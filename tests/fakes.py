"""Simulated receivers and broker. Nothing here talks to real hardware."""

import asyncio

from custom_components.ocstat.const import CLOUD_SOCKET
from custom_components.ocstat.hiflying import PORT, SEARCH

CLOUD_NETP = "TCP,Client,8804,www.ocstat-thermostat.com"
LOGIN = ("receivers", "secret")


class FakeBroker:
    """Answers MQTT CONNECT packets."""

    def __init__(self) -> None:
        self.server = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            self.server = None

    @staticmethod
    async def _client(reader, writer) -> None:
        packet = await reader.read(500)
        good = all(len(v).to_bytes(2, "big") + v.encode() in packet for v in LOGIN)
        writer.write(b"\x20\x02\x00" + (b"\x00" if good else b"\x05"))
        await writer.drain()
        writer.close()


class FakeReceiver(asyncio.DatagramProtocol):
    """HF-LPT230 as seen on firmware 4.13.31."""

    def __init__(self, ip: str, mac: str, broker: FakeBroker) -> None:
        self.ip, self.mac, self.broker = ip, mac, broker
        self.config = {
            "NETP": CLOUD_NETP,
            "SOCKB": CLOUD_SOCKET,
            "MQLOGIN": "admin,admin",
            "MQID": "ACCF23FF7310",
            "MQTOPIC": "up,down",
        }
        self.live = dict(self.config)
        self.reboots = 0
        self.writes: list[str] = []
        self.command_mode = False
        self.silent = False
        self.refuse: set[str] = set()
        self.forget_on_reboot = False
        self.drop_writes = 0
        self.empty_first = False
        self.lose_ok = 0
        self.swallow = False
        self.link_broken = False
        self.transport = None

    async def start(self) -> None:
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=(self.ip, PORT)
        )

    def stop(self) -> None:
        self.transport.close()

    def set_up(self) -> None:
        """Put into the wanted state."""
        self.config |= {
            "NETP": f"MQTT,{self.broker.port},127.0.0.1",
            "MQLOGIN": ",".join(LOGIN),
            "MQID": self.mac,
            "MQTOPIC": f"{self.mac}/up,{self.mac}/down",
        }
        self.live = dict(self.config)

    def power_cut(self) -> None:
        """Fall back to the cloud, as seen on the real receivers."""
        self.config["NETP"] = CLOUD_NETP
        self.live = dict(self.config)

    @property
    def link(self) -> bool:
        if not self.live["NETP"].startswith("MQTT"):
            return True
        return (
            not self.link_broken
            and self.broker.server is not None
            and self.live["NETP"] == f"MQTT,{self.broker.port},127.0.0.1"
            and self.live["MQLOGIN"] == ",".join(LOGIN)
        )

    def datagram_received(self, data: bytes, addr) -> None:
        if self.silent:
            return
        if (reply := self._answer(data)) is not None:
            self.transport.sendto(reply.encode(), addr)

    def _answer(self, data: bytes) -> str | None:
        if data == SEARCH:
            return f"{self.ip},{self.mac},HF-LPT230"
        if data == b"+ok":
            if self.lose_ok:
                self.lose_ok -= 1
                return None
            self.command_mode = True
            self.swallow = self.empty_first
            return None
        if not self.command_mode or not data.startswith(b"AT+"):
            return None
        if self.swallow:
            self.swallow = False
            return "\r\n"
        name, is_set, value = data.decode().strip()[3:].partition("=")
        if name == "Q":
            self.command_mode = False
            return None
        if name == "Z":
            self.reboots += 1
            self.command_mode = False
            self.live = dict(self.config)
            if self.forget_on_reboot:
                self.power_cut()
            return "+ok\r\n\r\n"
        if name == "TCPLK":
            return f"+ok={'on' if self.link else 'off'}\r\n\r\n"
        if name == "TCPLKB":
            return f"+ok={'off' if self.live['SOCKB'] == 'NONE' else 'on'}\r\n\r\n"
        if name.startswith("MQ") and not self.config["NETP"].startswith("MQTT"):
            return "+ERR=-4\r\n\r\n"
        if not is_set:
            return f"+ok={self.config[name]}\r\n\r\n"
        if self.drop_writes:
            self.drop_writes -= 1
            return None
        if name in self.refuse:
            return "+ERR=-4\r\n\r\n"
        self.writes.append(name)
        self.config[name] = value
        if name == "SOCKB":
            self.live[name] = value
        return "+ok\r\n\r\n"
