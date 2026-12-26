"""Check the receivers regularly and repair their connection."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from homeassistant.components import network
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import const
from .broker import BrokerError, check_broker
from .const import CONF_AUTO_REPAIR, CONF_KEEP_CLOUD, CONF_RECEIVERS, DOMAIN
from .hiflying import HiFlyingError, discover
from .receiver import Reading, Target, configure, read

_LOGGER = logging.getLogger(__name__)

type OcstatConfigEntry = ConfigEntry[OcstatCoordinator]


class Status(StrEnum):
    """Connection status of a receiver."""

    CONNECTED = "connected"
    NOT_CONNECTED = "not_connected"
    BROKER_UNAVAILABLE = "broker_unavailable"
    REPAIR_FAILED = "repair_failed"
    UNREACHABLE = "unreachable"


@dataclass(frozen=True)
class ReceiverState:
    """Shown by the entities."""

    status: Status
    ha_link: bool = False
    cloud_link: bool = False
    last_repair: datetime | None = None


@dataclass
class _Memory:
    """Kept between checks."""

    ip: str
    repairs: list[datetime] = field(default_factory=list)
    last_repair: datetime | None = None
    link_down: int = 0


def receiver_name(mac: str) -> str:
    """Return the default device name."""
    return f"Ocstat {mac[-4:]}"


class OcstatCoordinator(DataUpdateCoordinator[dict[str, ReceiverState]]):
    """Check all receivers, one after the other."""

    config_entry: OcstatConfigEntry

    def __init__(self, hass: HomeAssistant, entry: OcstatConfigEntry) -> None:
        """Initialize."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=const.CHECK_INTERVAL
        )
        self._memory = {mac: _Memory(ip) for mac, ip in entry.data[CONF_RECEIVERS].items()}
        self._lock = asyncio.Lock()
        # Off for the first check, so a repair never blocks the start of Home Assistant
        self.repairs_allowed = False

    def _target(self, mac: str) -> Target:
        data = self.config_entry.data
        return Target(
            mac=mac,
            host=data[CONF_HOST],
            port=data[CONF_PORT],
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            keep_cloud=self.config_entry.options.get(CONF_KEEP_CLOUD, True),
        )

    async def _broker_ok(self) -> bool:
        data = self.config_entry.data
        try:
            await check_broker(
                data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD]
            )
        except BrokerError as err:
            _LOGGER.debug("Broker check failed: %s", err)
            return False
        return True

    async def _async_update_data(self) -> dict[str, ReceiverState]:
        async with self._lock:
            return {mac: await self._check(mac) for mac in self._memory}

    async def _read(self, mac: str) -> Reading | None:
        """Read a receiver, and look for it once if its address changed."""
        memory = self._memory[mac]
        try:
            return await read(memory.ip, self._target(mac))
        except HiFlyingError as err:
            _LOGGER.debug("%s: %s", mac, err)
        try:
            found = await discover(
                str(ip) for ip in await network.async_get_ipv4_broadcast_addresses(self.hass)
            )
            if mac not in found:
                return None
            reading = await read(found[mac].ip, self._target(mac))
        except HiFlyingError as err:
            _LOGGER.debug("%s: %s", mac, err)
            return None
        if memory.ip != found[mac].ip:
            memory.ip = found[mac].ip
            data = self.config_entry.data
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**data, CONF_RECEIVERS: {**data[CONF_RECEIVERS], mac: memory.ip}},
            )
        return reading

    def _state(self, mac: str, status: Status, reading: Reading | None = None) -> ReceiverState:
        state = ReceiverState(status, last_repair=self._memory[mac].last_repair)
        if reading:
            state = replace(state, ha_link=reading.ha_link, cloud_link=reading.cloud_link)
        return state

    def _needs_repair(self, mac: str, reading: Reading) -> bool:
        return not reading.config_ok or self._memory[mac].link_down >= const.LINK_DOWN_CHECKS

    async def _check(self, mac: str) -> ReceiverState:
        memory = self._memory[mac]
        reading = await self._read(mac)
        if reading is None:
            return self._state(mac, Status.UNREACHABLE)
        if reading.config_ok and reading.ha_link:
            memory.link_down = 0
            ir.async_delete_issue(self.hass, DOMAIN, f"repair_failed_{mac}")
            return self._state(mac, Status.CONNECTED, reading)

        if not await self._broker_ok():
            # Rebooting a receiver cannot help, and it reconnects by itself
            memory.link_down = 0
            return self._state(mac, Status.BROKER_UNAVAILABLE, reading)
        memory.link_down = memory.link_down + 1 if reading.config_ok else 0

        if (
            not self.repairs_allowed
            or not self.config_entry.options.get(CONF_AUTO_REPAIR, True)
            or not self._needs_repair(mac, reading)
        ):
            return self._state(mac, Status.NOT_CONNECTED, reading)

        # Never act on a single reading: replies carry no request id
        await asyncio.sleep(const.CONFIRM_DELAY)
        reading = await self._read(mac)
        if reading is None:
            return self._state(mac, Status.UNREACHABLE)
        if reading.config_ok and reading.ha_link:
            return self._state(mac, Status.CONNECTED, reading)
        if not self._needs_repair(mac, reading):
            return self._state(mac, Status.NOT_CONNECTED, reading)

        now = dt_util.utcnow()
        memory.repairs = [t for t in memory.repairs if now - t < const.REPAIR_WINDOW]
        if len(memory.repairs) >= const.MAX_REPAIRS:
            self._report_failure(mac)
            return self._state(mac, Status.REPAIR_FAILED, reading)
        _LOGGER.warning("Receiver %s lost its connection settings, restoring them", mac)
        return await self._repair(mac)

    def _report_failure(self, mac: str) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"repair_failed_{mac}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="repair_failed",
            translation_placeholders={
                "name": receiver_name(mac),
                "tries": str(const.MAX_REPAIRS),
                "hours": str(int(const.REPAIR_WINDOW.total_seconds() // 3600)),
            },
        )

    async def _repair(self, mac: str) -> ReceiverState:
        """Configure a receiver and wait until it is connected."""
        memory = self._memory[mac]
        memory.repairs.append(dt_util.utcnow())
        memory.link_down = 0
        try:
            # Shielded: once started, settings and reboot belong together
            await asyncio.shield(
                self.hass.async_create_task(
                    configure(memory.ip, self._target(mac)), f"{DOMAIN} configure {mac}"
                )
            )
        except HiFlyingError as err:
            _LOGGER.warning("Could not configure receiver %s: %s", mac, err)
            reading = await self._read(mac)
            status = Status.NOT_CONNECTED if reading else Status.UNREACHABLE
            return self._state(mac, status, reading)

        reading = None
        await asyncio.sleep(const.REBOOT_WAIT)
        for attempt in range(const.VERIFY_TRIES):
            if attempt:
                await asyncio.sleep(const.VERIFY_INTERVAL)
            reading = await self._read(mac)
            if reading and reading.config_ok and reading.ha_link:
                memory.last_repair = dt_util.utcnow()
                ir.async_delete_issue(self.hass, DOMAIN, f"repair_failed_{mac}")
                _LOGGER.warning("Receiver %s is connected again", mac)
                return self._state(mac, Status.CONNECTED, reading)
        _LOGGER.warning("Receiver %s did not connect after it was configured", mac)
        status = Status.NOT_CONNECTED if reading else Status.UNREACHABLE
        return self._state(mac, status, reading)

    async def async_reconnect(self, mac: str) -> None:
        """Configure a receiver now (button). Also resets the limit of repairs."""
        async with self._lock:
            if not await self._broker_ok():
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="broker_unavailable"
                )
            # Also finds the receiver if its address changed
            if await self._read(mac) is None:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="unreachable")
            self._memory[mac].repairs.clear()
            state = await self._repair(mac)
            self.async_set_updated_data({**self.data, mac: state})
        if state.status is not Status.CONNECTED:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_connected")
