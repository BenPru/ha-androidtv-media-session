"""Exercise a real UI config flow, platform setup and unload in isolated HA."""

from pathlib import Path
import tempfile
import unittest

from test_mediasession import ADB_ENTITY, REMOTE_ENTITY, response

from homeassistant import loader, setup
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import entity_registry as er


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_ui_setup_four_entities_and_clean_unload(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "custom_components").symlink_to(
                Path(__file__).resolve().parents[1] / "custom_components",
                target_is_directory=True,
            )
            hass = HomeAssistant(directory)
            loader.async_setup(hass)
            hass.states.async_set(
                REMOTE_ENTITY, "on", {"current_activity": "com.disney.disneyplus"}
            )
            hass.states.async_set(ADB_ENTITY, "playing")

            async def adb(call):
                return response()

            try:
                configured = await async_from_config_dict(
                    {
                        "http": {"server_host": "127.0.0.1", "server_port": 18138},
                        "frontend": {},
                    },
                    hass,
                )
                self.assertIsNotNone(configured)
                self.assertTrue(
                    await setup.async_setup_component(hass, "androidtv", {})
                )
                hass.services.async_register(
                    "androidtv",
                    "adb_command",
                    adb,
                    supports_response=SupportsResponse.ONLY,
                )
                flow = await hass.config_entries.flow.async_init(
                    "androidtv_media_session", context={"source": "user"}
                )
                result = await hass.config_entries.flow.async_configure(
                    flow["flow_id"],
                    {
                        "name": "Test TV",
                        "adb_entity": ADB_ENTITY,
                        "remote_entity": REMOTE_ENTITY,
                        "poll_interval": 5,
                        "cover_lookup": False,
                    },
                )
                self.assertEqual(result["type"], "create_entry")
                await hass.async_block_till_done()
                config_entry = result["result"]
                entities = er.async_entries_for_config_entry(
                    er.async_get(hass), config_entry.entry_id
                )
                self.assertEqual(len(entities), 4)
                player = next(e for e in entities if e.domain == "media_player")
                state = hass.states.get(player.entity_id)
                self.assertEqual(state.state, "playing")
                self.assertEqual(state.attributes["media_duration"], 3000)
                self.assertEqual(state.attributes["media_subtitle"], "S2:F3 Episode 3")
                self.assertTrue(
                    await hass.config_entries.async_unload(config_entry.entry_id)
                )
                self.assertEqual(hass.states.get(REMOTE_ENTITY).state, "on")
            finally:
                await hass.async_stop()
