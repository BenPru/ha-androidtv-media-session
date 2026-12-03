"""UI configuration using existing Android TV and Android Debug Bridge entities."""

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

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


def options_schema(defaults: dict[str, Any]) -> dict:
    """Keep external requests opt-in and bound the ADB polling rate."""
    return {
        vol.Required(
            CONF_POLL_INTERVAL,
            default=defaults.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=2, max=60, step=1, mode=selector.NumberSelectorMode.BOX
            )
        ),
        vol.Required(
            CONF_COVER_LOOKUP, default=defaults.get(CONF_COVER_LOOKUP, False)
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_PRIME_LOOKUP, default=defaults.get(CONF_PRIME_LOOKUP, False)
        ): selector.BooleanSelector(),
    }


class MediaSessionConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one combined player per existing ADB player."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_NAME].strip():
                errors[CONF_NAME] = "invalid_name"
            elif any(
                self.hass.states.get(user_input[key]) is None
                for key in (CONF_ADB_ENTITY, CONF_REMOTE_ENTITY)
            ) or (
                user_input.get(CONF_VOLUME_ENTITY)
                and self.hass.states.get(user_input[CONF_VOLUME_ENTITY]) is None
            ):
                errors["base"] = "entity_missing"
            else:
                await self.async_set_unique_id(user_input[CONF_ADB_ENTITY])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_NAME].strip(), data=user_input
                )
        schema = {
            vol.Required(CONF_NAME, default="Android TV"): str,
            vol.Required(CONF_ADB_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="media_player", integration="androidtv"
                )
            ),
            vol.Required(CONF_REMOTE_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="remote", integration="androidtv_remote"
                )
            ),
            vol.Optional(CONF_VOLUME_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player")
            ),
            **options_schema({}),
        }
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema(schema), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return MediaSessionOptionsFlow()


class MediaSessionOptionsFlow(config_entries.OptionsFlow):
    """Adjust privacy and polling without touching existing connection entries."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                options_schema({**self.config_entry.data, **self.config_entry.options})
            ),
        )
