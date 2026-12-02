"""Shared device identity for the combined player and sensors."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MediaSessionCoordinator


class MediaSessionEntity(CoordinatorEntity[MediaSessionCoordinator]):
    """Represent one configured TV without exposing host addresses or ADB keys."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MediaSessionCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Android TV",
            model="MediaSession over existing ADB connection",
        )
