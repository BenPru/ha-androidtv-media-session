"""Now-playing text, remaining seconds, and estimated end time."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from math import ceil

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MediaSessionConfigEntry
from .coordinator import MediaSessionCoordinator
from .entity import MediaSessionEntity
from .models import Snapshot


@dataclass(frozen=True, kw_only=True)
class MediaSessionSensorDescription(SensorEntityDescription):
    """Describe the value derived from a complete snapshot."""

    value_fn: Callable[[Snapshot], str | int | datetime | None]


def remaining_seconds(data: Snapshot) -> int | None:
    remaining = data.remaining(dt_util.utcnow())
    return ceil(remaining) if remaining is not None else None


SENSORS = (
    MediaSessionSensorDescription(
        key="now_playing",
        translation_key="now_playing",
        icon="mdi:television-play",
        value_fn=lambda data: data.now_playing,
    ),
    MediaSessionSensorDescription(
        key="remaining",
        translation_key="remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:timer-sand",
        value_fn=remaining_seconds,
    ),
    MediaSessionSensorDescription(
        key="end_time",
        translation_key="end_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-end",
        value_fn=lambda data: data.end_time,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MediaSessionConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create three recorder-compatible native sensor entities."""
    async_add_entities(
        MediaSessionSensor(entry.runtime_data, description) for description in SENSORS
    )


class MediaSessionSensor(MediaSessionEntity, SensorEntity):
    """Expose unavailable rather than stale or invented timing information."""

    entity_description: MediaSessionSensorDescription

    def __init__(
        self,
        coordinator: MediaSessionCoordinator,
        description: MediaSessionSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> str | int | datetime | None:
        return self.entity_description.value_fn(self.coordinator.data)
