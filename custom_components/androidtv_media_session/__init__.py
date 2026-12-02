"""Android TV MediaSession integration."""

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, FRONTEND_PATH, FRONTEND_URL
from .coordinator import MediaSessionCoordinator

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
type MediaSessionConfigEntry = ConfigEntry[MediaSessionCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the dialog globally, including outside Lovelace dashboards."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                FRONTEND_PATH,
                str(Path(__file__).parent / "www" / "more-info.js"),
                cache_headers=False,
            )
        ]
    )
    add_extra_js_url(hass, FRONTEND_URL)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: MediaSessionConfigEntry
) -> bool:
    """Initialize the existing ADB source and forward its combined entities."""
    coordinator = MediaSessionCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_start_listening()
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(
    hass: HomeAssistant, entry: MediaSessionConfigEntry
) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: MediaSessionConfigEntry
) -> bool:
    """Keep the original Android TV and ADB integrations untouched."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
