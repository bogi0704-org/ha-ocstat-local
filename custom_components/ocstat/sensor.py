"""Status and time of the last repair."""

from datetime import datetime

from homeassistant.components.sensor import RestoreSensor, SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OcstatConfigEntry, OcstatCoordinator, Status
from .entity import OcstatEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OcstatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    for mac in entry.runtime_data.data:
        async_add_entities(
            [OcstatStatus(entry.runtime_data, mac), OcstatLastRepair(entry.runtime_data, mac)]
        )


class OcstatStatus(OcstatEntity, SensorEntity):
    """Connection status."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = [status.value for status in Status]

    def __init__(self, coordinator: OcstatCoordinator, mac: str) -> None:
        """Initialize."""
        super().__init__(coordinator, mac, "status")

    @property
    def native_value(self) -> str:
        """Return the status."""
        return self.state_data.status.value


class OcstatLastRepair(OcstatEntity, RestoreSensor):
    """When the connection was last restored. Kept over a restart."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: OcstatCoordinator, mac: str) -> None:
        """Initialize."""
        super().__init__(coordinator, mac, "last_repair")
        self._restored: datetime | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) and isinstance(
            last.native_value, datetime
        ):
            self._restored = last.native_value

    @property
    def native_value(self) -> datetime | None:
        """Return the time."""
        return self.state_data.last_repair or self._restored
