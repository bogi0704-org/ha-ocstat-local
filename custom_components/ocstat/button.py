"""Button to restore the connection by hand."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OcstatConfigEntry
from .entity import OcstatEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OcstatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_entities(
        OcstatReconnectButton(entry.runtime_data, mac, "reconnect")
        for mac in entry.runtime_data.data
    )


class OcstatReconnectButton(OcstatEntity, ButtonEntity):
    """Write the configuration again and reboot the Wi-Fi module."""

    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        """Handle the press."""
        await self.coordinator.async_reconnect(self._mac)
