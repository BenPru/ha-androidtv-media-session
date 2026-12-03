"""A native combined media player without replacing the existing integrations."""

from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MediaSessionConfigEntry
from .coordinator import MediaSessionCoordinator
from .entity import MediaSessionEntity

VOLUME_FEATURES = (
    MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_MUTE
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MediaSessionConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one player for the configured TV."""
    async_add_entities([MediaSessionPlayer(entry.runtime_data)])


class MediaSessionPlayer(MediaSessionEntity, MediaPlayerEntity):
    """Read metadata through ADB and delegate commands to the original entities."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_media_image_remotely_accessible = False

    def __init__(self, coordinator: MediaSessionCoordinator) -> None:
        super().__init__(coordinator, "media_player")

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        source = self.hass.states.get(self.coordinator.volume_entity)
        volume = int(source.attributes.get("supported_features", 0)) if source else 0
        return (
            MediaPlayerEntityFeature.PLAY
            | MediaPlayerEntityFeature.PAUSE
            | MediaPlayerEntityFeature.STOP
            | MediaPlayerEntityFeature.TURN_ON
            | MediaPlayerEntityFeature.TURN_OFF
            | (MediaPlayerEntityFeature(volume) & VOLUME_FEATURES)
        )

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState(self.coordinator.data.state)

    @property
    def app_id(self) -> str | None:
        return self.coordinator.data.app_id

    @property
    def app_name(self) -> str | None:
        return self.coordinator.data.app_name

    @property
    def media_title(self) -> str | None:
        return self.coordinator.data.title

    @property
    def media_series_title(self) -> str | None:
        return self.coordinator.data.series_title

    @property
    def media_season(self) -> str | None:
        value = self.coordinator.data.season
        return str(value) if value is not None else None

    @property
    def media_episode(self) -> str | None:
        value = self.coordinator.data.episode
        return str(value) if value is not None else None

    @property
    def media_content_id(self) -> str | None:
        return self.coordinator.data.content_id

    @property
    def media_content_type(self) -> MediaType | None:
        if not self.coordinator.data.title:
            return None
        return MediaType.TVSHOW if self.media_season is not None else MediaType.VIDEO

    @property
    def media_duration(self) -> float | None:
        return self.coordinator.data.duration

    @property
    def media_position(self) -> float | None:
        return self.coordinator.data.position

    @property
    def media_position_updated_at(self) -> datetime:
        return self.coordinator.data.sampled_at

    @property
    def media_image_url(self) -> str | None:
        return self.coordinator.cover.url if self.coordinator.cover else None

    @property
    def volume_level(self) -> float | None:
        source = self.hass.states.get(self.coordinator.volume_entity)
        return source.attributes.get("volume_level") if source else None

    @property
    def is_volume_muted(self) -> bool | None:
        source = self.hass.states.get(self.coordinator.volume_entity)
        return source.attributes.get("is_volume_muted") if source else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "custom_ui_more_info": "more-info-androidtv-media-session",
            "media_subtitle": self.coordinator.data.subtitle,
            "playback_speed": self.coordinator.data.playback_speed,
            "media_image_source": (
                self.coordinator.cover.source if self.coordinator.cover else None
            ),
            "cover_status": self.coordinator.cover_status,
            "prime_lookup_status": self.coordinator.prime_status,
            "media_metadata_source": self.coordinator.prime_source,
        }

    async def _remote(self, service: str, **data: Any) -> None:
        await self.hass.services.async_call(
            "remote",
            service,
            {"entity_id": self.coordinator.remote_entity, **data},
            blocking=True,
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self) -> None:
        await self._remote("turn_on")

    async def async_turn_off(self) -> None:
        await self._remote("turn_off")

    async def async_media_play(self) -> None:
        await self._remote("send_command", command="MEDIA_PLAY")

    async def async_media_pause(self) -> None:
        await self._remote("send_command", command="MEDIA_PAUSE")

    async def async_media_stop(self) -> None:
        await self._remote("send_command", command="MEDIA_STOP")

    async def _volume(self, service: str, **data: Any) -> None:
        await self.hass.services.async_call(
            "media_player",
            service,
            {"entity_id": self.coordinator.volume_entity, **data},
            blocking=True,
        )
        await self.coordinator.async_request_refresh()

    async def async_set_volume_level(self, volume: float) -> None:
        await self._volume("volume_set", volume_level=volume)

    async def async_mute_volume(self, mute: bool) -> None:
        await self._volume("volume_mute", is_volume_muted=mute)

    async def async_volume_up(self) -> None:
        await self._volume("volume_up")

    async def async_volume_down(self) -> None:
        await self._volume("volume_down")
