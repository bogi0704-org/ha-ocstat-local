"""Wanted configuration of a receiver: MQTT on socket A, manufacturer cloud on socket B."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field

from .const import CLOUD_SOCKET
from .hiflying import HiFlyingClient, HiFlyingError


@dataclass(frozen=True)
class Target:
    """Where a receiver should connect to."""

    mac: str
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    keep_cloud: bool = True

    @property
    def netp(self) -> str:
        """Socket A."""
        return f"MQTT,{self.port},{self.host}"

    @property
    def sockb(self) -> str:
        """Socket B."""
        return CLOUD_SOCKET if self.keep_cloud else "NONE"

    @property
    def login(self) -> str:
        """Broker login."""
        return f"{self.username},{self.password}"

    @property
    def topics(self) -> str:
        """Publish and subscribe topic."""
        return f"{self.mac}/up,{self.mac}/down"


@dataclass(frozen=True)
class Reading:
    """What a receiver reported."""

    config_ok: bool
    ha_link: bool
    cloud_link: bool


def _same(left: str, right: str) -> bool:
    return left.lower() == right.lower()


async def read(ip: str, target: Target) -> Reading:
    """Read the configuration and both links. Changes nothing."""
    async with HiFlyingClient(ip, target.mac) as client:
        on_mqtt = _same(await client.get("NETP"), target.netp)
        link = await client.get("TCPLK") == "on"
        cloud_configured = "ocstat" in (sockb := await client.get("SOCKB")).lower()
        cloud_link = cloud_configured and await client.get("TCPLKB") == "on"
        config_ok = on_mqtt and _same(sockb, target.sockb)
        # MQTT settings only exist in MQTT mode
        if on_mqtt:
            config_ok = (
                config_ok
                and _same(await client.get("MQID"), target.mac)
                and await client.get("MQTOPIC") == target.topics
                and (link or await client.get("MQLOGIN") == target.login)
            )
    return Reading(config_ok, on_mqtt and link, cloud_link)


async def configure(ip: str, target: Target) -> None:
    """Write the wanted configuration and reboot the module.

    Nothing on socket A is live before the reboot. If a value is not accepted, the old
    socket A setting is put back and the module is not rebooted.
    """
    async with HiFlyingClient(ip, target.mac) as client:
        old = await client.get("NETP")
        try:
            # The module refuses the MQTT settings until socket A is set to MQTT
            await client.set("NETP", target.netp)
            await client.set("MQLOGIN", target.login)
            await client.set("MQID", target.mac)
            await client.set("MQTOPIC", target.topics)
            if not _same(await client.get("SOCKB"), target.sockb):
                await client.set("SOCKB", target.sockb)
        except Exception:
            with suppress(HiFlyingError):
                await client.set("NETP", old)
            raise
        await client.reboot()


async def is_ocstat(ip: str, mac: str) -> bool:
    """Tell an Ocstat receiver from other devices with the same Wi-Fi module."""
    async with HiFlyingClient(ip, mac) as client:
        netp = await client.get("NETP")
        if "ocstat" in netp.lower() or "ocstat" in (await client.get("SOCKB")).lower():
            return True
        return netp.upper().startswith("MQTT") and _same(
            await client.get("MQTOPIC"), f"{mac}/up,{mac}/down"
        )
