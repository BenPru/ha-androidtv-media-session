"""One bounded ADB query, source-change refresh, and independent cover lookup."""

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
import time
from typing import Any

from aiohttp import ClientError

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .adb import build_command
from .const import (
    CONF_ADB_ENTITY,
    CONF_COVER_LOOKUP,
    CONF_POLL_INTERVAL,
    CONF_REMOTE_ENTITY,
    CONF_VOLUME_ENTITY,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
)
from .covers import CACHE_TTL, Cover, CoverLookup
from .models import Snapshot, parse_response

_LOGGER = logging.getLogger(__name__)
SOURCE_ATTRIBUTES = (
    "current_activity",
    "app_id",
    "app_name",
    "volume_level",
    "is_volume_muted",
    "supported_features",
)


def source_changed(event: Event) -> bool:
    """Ignore adb_response writes, which would otherwise create a refresh loop."""
    old = event.data.get("old_state")
    new = event.data.get("new_state")
    return (
        old is None
        or new is None
        or old.state != new.state
        or any(
            old.attributes.get(key) != new.attributes.get(key)
            for key in SOURCE_ATTRIBUTES
        )
    )


class MediaSessionCoordinator(DataUpdateCoordinator[Snapshot]):
    """Update all entities from the same atomic MediaSession snapshot."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        config: dict[str, Any] = {**entry.data, **entry.options}
        self.adb_entity = config[CONF_ADB_ENTITY]
        self.remote_entity = config[CONF_REMOTE_ENTITY]
        self.volume_entity = config.get(CONF_VOLUME_ENTITY) or self.adb_entity
        self.cover_enabled = config.get(CONF_COVER_LOOKUP, False)
        self.cover: Cover | None = None
        self.cover_status = "disabled" if not self.cover_enabled else "no_title"
        self._cover_lookup = CoverLookup(hass, entry.entry_id)
        self._cover_key: tuple[str, str | None] | None = None
        self._cover_task: asyncio.Task[None] | None = None
        self._cover_refresh_at = 0.0
        self._dex = b""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=config.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)
            ),
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=0, immediate=True
            ),
        )

    async def _async_setup(self) -> None:
        self._dex = await self.hass.async_add_executor_job(
            (Path(__file__).parent / "helper" / "classes.dex").read_bytes
        )

    @callback
    def async_start_listening(self) -> None:
        """Register after the first successful query and remove on entry unload."""
        self.entry.async_on_unload(
            async_track_state_change_event(
                self.hass,
                {self.adb_entity, self.remote_entity, self.volume_entity},
                self._async_source_changed,
            )
        )

    @callback
    def _async_source_changed(self, event: Event) -> None:
        if source_changed(event):
            self.entry.async_create_background_task(
                self.hass, self.async_request_refresh(), "MediaSession source refresh"
            )

    async def _async_update_data(self) -> Snapshot:
        remote = self.hass.states.get(self.remote_entity)
        if remote is None or remote.state in {STATE_UNAVAILABLE, STATE_UNKNOWN}:
            self._update_cover(None)
            raise UpdateFailed("The selected Android TV remote is unavailable")
        if remote.state == STATE_OFF:
            self._update_cover(None)
            return Snapshot(state="off", sampled_at=dt_util.utcnow())
        adb = self.hass.states.get(self.adb_entity)
        if adb is None or adb.state in {STATE_UNAVAILABLE, STATE_UNKNOWN}:
            self._update_cover(None)
            raise UpdateFailed(
                "The selected Android Debug Bridge player is unavailable"
            )
        foreground = (
            remote.attributes.get("current_activity")
            or adb.attributes.get("app_id")
            or adb.attributes.get("app_name")
            or ""
        )
        try:
            if not isinstance(foreground, str):
                raise ValueError("Invalid foreground Android package")
            command = build_command(self._dex, foreground)
            async with asyncio.timeout(12):
                response = await self.hass.services.async_call(
                    "androidtv",
                    "adb_command",
                    {"entity_id": self.adb_entity, "command": command},
                    blocking=True,
                    return_response=True,
                )
            sample = parse_response(response, self.adb_entity, dt_util.utcnow())
        except (HomeAssistantError, TimeoutError, ValueError) as err:
            self._update_cover(None)
            raise UpdateFailed(f"ADB MediaSession query failed: {err}") from err
        self._update_cover((sample.title, sample.app_id) if sample.title else None)
        return sample

    @callback
    def _update_cover(self, key: tuple[str, str | None] | None) -> None:
        if not self.cover_enabled:
            return
        if key == self._cover_key and (
            key is None
            or (self._cover_task is not None and not self._cover_task.done())
            or time.monotonic() < self._cover_refresh_at
        ):
            return
        if self._cover_task is not None:
            self._cover_task.cancel()
        self._cover_key = key
        self._cover_refresh_at = time.monotonic() + CACHE_TTL
        self.cover = None
        self.cover_status = "no_title" if key is None else "loading"
        if key is not None:
            self._cover_task = self.entry.async_create_background_task(
                self.hass, self._async_find_cover(key), "MediaSession cover lookup"
            )

    async def _async_find_cover(self, key: tuple[str, str | None]) -> None:
        try:
            cover = await self._cover_lookup.async_find(*key)
        except (ClientError, TimeoutError, ValueError, OSError) as err:
            _LOGGER.warning("TVmaze cover lookup failed: %s", err)
            if key == self._cover_key:
                self.cover_status = "error"
                self._cover_refresh_at = time.monotonic() + 300
                self.async_update_listeners()
            return
        if key == self._cover_key:
            self.cover = cover
            self.cover_status = "matched" if cover else "not_found"
            if self.data and (self.data.title, self.data.app_id) == key:
                self.async_update_listeners()
