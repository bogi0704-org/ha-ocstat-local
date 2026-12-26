"""Connection sensors."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OcstatConfigEntry
from .entity import OcstatEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OcstatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        OcstatLinkSensor(entry.runtime_data, mac, key)
        for mac in entry.runtime_data.data
        for key in ("ha_link", "cloud_link")
    )


class OcstatLinkSensor(OcstatEntity, BinarySensorEntity):
    """On while the receiver is connected."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """Return true if connected."""
        return getattr(self.state_data, self._attr_translation_key)
