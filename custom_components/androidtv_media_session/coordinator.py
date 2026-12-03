"""One bounded ADB query, source-change refresh, and independent cover lookup."""

import asyncio
from dataclasses import replace
from datetime import timedelta
import logging
from pathlib import Path
import sqlite3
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
    CONF_PRIME_LOOKUP,
    CONF_REMOTE_ENTITY,
    CONF_VOLUME_ENTITY,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
)
from .covers import CACHE_TTL, Cover, CoverLookup
from .models import Snapshot, parse_response
from .prime import CACHE_TTL as PRIME_CACHE_TTL
from .prime import CONTENT_ID, PRIME_APP, PrimeLookup, PrimeMetadata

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
        self.prime_enabled = config.get(CONF_PRIME_LOOKUP, False)
        self._prime_lookup = PrimeLookup(
            Path(hass.config.path(".storage", f"{DOMAIN}.prime.sqlite3"))
        )
        self._prime_key: str | None = None
        self._prime_metadata: PrimeMetadata | None = None
        self._prime_task: asyncio.Task[None] | None = None
        self._prime_retry_at = 0.0
        self._prime_refresh_at = 0.0
        self.prime_status = "disabled" if not self.prime_enabled else "no_content"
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
            self._update_prime(None)
            self._update_cover(None)
            raise UpdateFailed("The selected Android TV remote is unavailable")
        if remote.state == STATE_OFF:
            self._update_prime(None)
            self._update_cover(None)
            return Snapshot(state="off", sampled_at=dt_util.utcnow())
        adb = self.hass.states.get(self.adb_entity)
        if adb is None or adb.state in {STATE_UNAVAILABLE, STATE_UNKNOWN}:
            self._update_prime(None)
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
            self._update_prime(None)
            self._update_cover(None)
            raise UpdateFailed(f"ADB MediaSession query failed: {err}") from err
        key = (
            sample.content_id
            if sample.app_id == PRIME_APP
            and sample.content_id
            and CONTENT_ID.fullmatch(sample.content_id)
            and sample.state in {"playing", "paused", "buffering"}
            else None
        )
        self._update_prime(key)
        sample = self._enrich_prime(sample)
        self._update_cover((sample.title, sample.app_id) if sample.title else None)
        return sample

    def _enrich_prime(self, sample: Snapshot) -> Snapshot:
        metadata = self._prime_metadata
        if (
            metadata is None
            or sample.app_id != PRIME_APP
            or sample.content_id != metadata.content_id
            or sample.state not in {"playing", "paused", "buffering"}
        ):
            return sample
        return replace(
            sample,
            title=sample.title or metadata.title,
            duration=sample.duration or metadata.duration,
        )

    @property
    def prime_source(self) -> str | None:
        metadata = self._prime_metadata
        if metadata and self.data and self.data.content_id == metadata.content_id:
            return metadata.source
        return None

    @callback
    def _update_prime(self, key: str | None) -> None:
        if not self.prime_enabled:
            return
        if key == self._prime_key and (
            key is None
            or (
                self._prime_metadata is not None
                and time.monotonic() < self._prime_refresh_at
            )
            or (self._prime_task is not None and not self._prime_task.done())
            or time.monotonic() < self._prime_retry_at
        ):
            return
        if self._prime_task is not None:
            self._prime_task.cancel()
        self._prime_key = key
        self._prime_metadata = None
        self._cover_key = None
        self.cover = None
        self.prime_status = "loading" if key else "no_content"
        self._prime_retry_at = time.monotonic() + 300
        if key:
            self._prime_task = self.entry.async_create_background_task(
                self.hass, self._async_find_prime(key), "Prime content-ID lookup"
            )

    async def _async_find_prime(self, key: str) -> None:
        try:
            metadata = await self.hass.async_add_executor_job(
                self._prime_lookup.find, key
            )
        except (OSError, ValueError, sqlite3.Error) as err:
            _LOGGER.warning("Prime content-ID lookup failed: %s", err)
            if key == self._prime_key:
                self.prime_status = "error"
                self.async_update_listeners()
            return
        if key != self._prime_key:
            return
        self._prime_metadata = metadata
        self._prime_refresh_at = time.monotonic() + PRIME_CACHE_TTL
        self.prime_status = "matched"
        if (
            self.last_update_success
            and self.data
            and self.data.app_id == PRIME_APP
            and self.data.content_id == key
        ):
            sample = self._enrich_prime(self.data)
            self._update_cover((sample.title, sample.app_id) if sample.title else None)
            self.async_set_updated_data(sample)

    @callback
    def _update_cover(self, key: tuple[str, str | None] | None) -> None:
        metadata = self._prime_metadata
        if (
            key
            and key[1] == PRIME_APP
            and metadata
            and metadata.image_url
            and metadata.content_id == self._prime_key
        ):
            if self._cover_task is not None:
                self._cover_task.cancel()
            self._cover_key = key
            self.cover = Cover(metadata.image_url, metadata.source)
            self.cover_status = "matched"
            return
        if not self.cover_enabled:
            self.cover = None
            self.cover_status = "disabled"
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
