"""Keep SmartTherm / Ocstat thermostat receivers connected to Home Assistant."""

from __future__ import annotations

from datetime import datetime

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later

from . import const
from .coordinator import OcstatConfigEntry, OcstatCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: OcstatConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = OcstatCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _allow_repairs(_: datetime) -> None:
        coordinator.repairs_allowed = True
        await coordinator.async_refresh()

    entry.async_on_unload(async_call_later(hass, const.FIRST_REPAIR_DELAY, _allow_repairs))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OcstatConfigEntry) -> bool:
    """Unload. The receivers keep their configuration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
