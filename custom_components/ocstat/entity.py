"""Base entity."""

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OcstatCoordinator, ReceiverState, receiver_name


class OcstatEntity(CoordinatorEntity[OcstatCoordinator]):
    """An entity of one receiver."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OcstatCoordinator, mac: str, key: str) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._mac = mac
        self._attr_translation_key = key
        self._attr_unique_id = f"{mac}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, mac)},
            connections={(CONNECTION_NETWORK_MAC, format_mac(mac))},
            manufacturer="Ocstat / SmartTherm",
            model="Wi-Fi receiver (HF-LPT230)",
            name=receiver_name(mac),
        )

    @property
    def state_data(self) -> ReceiverState:
        """Return the state of this receiver."""
        return self.coordinator.data[self._mac]
