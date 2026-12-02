"""Focused behavior tests against the installed Home Assistant runtime."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, State, SupportsResponse
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.androidtv_media_session import async_setup
from custom_components.androidtv_media_session.adb import build_command
from custom_components.androidtv_media_session.config_flow import (
    MediaSessionConfigFlow,
    options_schema,
)
from custom_components.androidtv_media_session.const import (
    CONF_ADB_ENTITY,
    CONF_COVER_LOOKUP,
    CONF_REMOTE_ENTITY,
    DOMAIN,
)
from custom_components.androidtv_media_session.coordinator import (
    MediaSessionCoordinator,
    source_changed,
)
from custom_components.androidtv_media_session.covers import (
    Cover,
    CoverLookup,
    _cover_from_show,
    select_show,
)
from custom_components.androidtv_media_session.media_player import MediaSessionPlayer
from custom_components.androidtv_media_session.models import parse_response
from custom_components.androidtv_media_session.sensor import SENSORS, MediaSessionSensor

ADB_ENTITY = "media_player.test_adb"
REMOTE_ENTITY = "remote.test_tv"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
SAMPLE = {
    "state": "playing",
    "app_id": "com.disney.disneyplus",
    "title": "Example Show",
    "subtitle": "S2:F3 Episode 3",
    "duration": 3000,
    "position": 1000,
    "playback_speed": 1,
    "series_title": "Example Show",
    "season": "2",
    "episode": "3",
}


def response(data=None):
    return {ADB_ENTITY: {"adb_response": json.dumps(SAMPLE if data is None else data)}}


def entry(**config):
    return ConfigEntry(
        domain=DOMAIN,
        title="Test TV",
        version=1,
        minor_version=1,
        data={
            CONF_ADB_ENTITY: ADB_ENTITY,
            CONF_REMOTE_ENTITY: REMOTE_ENTITY,
            **config,
        },
        options={},
        source="user",
        state=ConfigEntryState.SETUP_IN_PROGRESS,
        unique_id=ADB_ENTITY,
        discovery_keys={},
        subentries_data=[],
    )


class SnapshotTests(unittest.TestCase):
    def test_full_metadata_and_exact_subtitle(self):
        data = parse_response(response(), ADB_ENTITY, NOW)
        self.assertEqual(data.duration, 3000)
        self.assertEqual(data.subtitle, "S2:F3 Episode 3")
        self.assertEqual((data.season, data.episode), (2, 3))
        self.assertEqual(data.now_playing, "Disney+: Example Show")

    def test_playing_extrapolates_and_pause_freezes(self):
        data = parse_response(response(), ADB_ENTITY, NOW)
        later = NOW + timedelta(seconds=10)
        self.assertEqual(data.remaining(later), 1990)
        paused = replace(data, state="paused")
        self.assertEqual(paused.remaining(later), 2000)
        self.assertIsNone(paused.end_time)
        buffering = replace(data, state="buffering")
        self.assertEqual(buffering.remaining(later), 2000)

    def test_speed_and_end_time(self):
        data = parse_response(
            response({**SAMPLE, "playback_speed": 2}), ADB_ENTITY, NOW
        )
        self.assertEqual(data.remaining(NOW + timedelta(seconds=10)), 1980)
        self.assertEqual(data.end_time, NOW + timedelta(seconds=1000))
        self.assertIsNone(replace(data, playback_speed=0).end_time)

    def test_missing_duration_and_idle_clear_timing(self):
        data = parse_response(response({"state": "playing"}), ADB_ENTITY, NOW)
        self.assertIsNone(data.remaining())
        self.assertIsNone(data.end_time)
        data = parse_response(response({**SAMPLE, "state": "idle"}), ADB_ENTITY, NOW)
        self.assertIsNone(data.title)
        self.assertIsNone(data.duration)
        self.assertIsNone(data.subtitle)

    def test_missing_invalid_adb_replies_are_explicit_errors(self):
        replies = (
            None,
            {},
            {ADB_ENTITY: None},
            {ADB_ENTITY: {}},
            {ADB_ENTITY: {"adb_response": None}},
            {ADB_ENTITY: {"adb_response": "Java exception"}},
            response([]),
            response({"state": "invalid"}),
            response({"state": ["playing"]}),
        )
        for reply in replies:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_response(reply, ADB_ENTITY, NOW)

    def test_invalid_numbers_are_not_published(self):
        for key in ("duration", "position", "playback_speed"):
            for value in (True, -1, "100", float("nan"), float("inf")):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    parse_response(response({**SAMPLE, key: value}), ADB_ENTITY, NOW)

    def test_position_is_clamped_and_remaining_never_negative(self):
        data = parse_response(response({**SAMPLE, "position": 4000}), ADB_ENTITY, NOW)
        self.assertEqual(data.position, 3000)
        self.assertEqual(data.remaining(NOW + timedelta(seconds=100)), 0)

    def test_nul_characters_cannot_break_postgres_recorder(self):
        data = parse_response(
            response({**SAMPLE, "title": "Example\x00 Show"}), ADB_ENTITY, NOW
        )
        self.assertEqual(data.now_playing, "Disney+: Example Show")

    def test_foreground_argument_cannot_inject_shell_syntax(self):
        command = build_command(b"synthetic-dex", "com.example.player")
        self.assertTrue(command.endswith('"com.example.player"'))
        for value in ('app"; id; "', "$(id)", "app\nid", "app`id`"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_command(b"synthetic-dex", value)


class CoverTests(unittest.TestCase):
    def test_exact_title_and_platform_disambiguate(self):
        other = {"name": "Example Show", "webChannel": {"name": "Netflix"}}
        preferred = {"name": "Example Show", "webChannel": {"name": "Disney+"}}
        results = [{"show": other}, {"show": preferred}]
        self.assertIs(
            select_show(results, "example show!", "com.disney.disneyplus"), preferred
        )
        self.assertIsNone(select_show(results, "Example Show", "unknown.app"))
        self.assertIsNone(select_show(results, "Wrong title", "com.disney.disneyplus"))

    def test_external_image_hosts_are_not_trusted(self):
        for image in (
            {"original": "http://static.tvmaze.com/example.jpg"},
            {"original": "https://example.invalid/example.jpg"},
            "malformed image",
        ):
            with self.subTest(image=image), self.assertRaises(ValueError):
                _cover_from_show(
                    {"image": image, "url": "https://www.tvmaze.com/shows/123/example"}
                )


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.directory.name)
        self.config_entry = entry()
        self.coordinator = MediaSessionCoordinator(self.hass, self.config_entry)
        self.reply = response()
        self.calls = []
        self.hass.states.async_set(
            REMOTE_ENTITY, "on", {"current_activity": "com.disney.disneyplus"}
        )
        self.hass.states.async_set(ADB_ENTITY, "idle")

        async def adb_service(call):
            self.calls.append(call.data)
            return self.reply

        self.hass.services.async_register(
            "androidtv",
            "adb_command",
            adb_service,
            supports_response=SupportsResponse.ONLY,
        )

    async def asyncTearDown(self):
        await self.hass.async_stop()
        self.directory.cleanup()

    async def test_real_service_response_and_bundled_helper(self):
        await self.coordinator.async_config_entry_first_refresh()
        self.assertEqual(self.coordinator.data.title, "Example Show")
        self.assertIn("app_process", self.calls[0]["command"])
        self.assertTrue(self.coordinator._dex.startswith(b"dex\n"))

    async def test_off_does_not_contact_adb(self):
        self.hass.states.async_set(REMOTE_ENTITY, "off")
        sample = await self.coordinator._async_update_data()
        self.assertEqual(sample.state, "off")
        self.assertIsNone(sample.title)
        self.assertEqual(self.calls, [])

    async def test_startup_none_response_becomes_unavailable_then_recovers(self):
        await self.coordinator.async_refresh()
        self.reply = None
        with self.assertLogs(
            "custom_components.androidtv_media_session.coordinator", level="ERROR"
        ):
            await self.coordinator.async_refresh()
        self.assertFalse(self.coordinator.last_update_success)
        self.reply = response()
        await self.coordinator.async_refresh()
        self.assertTrue(self.coordinator.last_update_success)

    async def test_unknown_source_is_not_a_successful_empty_player(self):
        self.hass.states.async_set(REMOTE_ENTITY, "unavailable")
        with self.assertRaises(UpdateFailed):
            await self.coordinator._async_update_data()

    async def test_source_response_attribute_does_not_trigger_feedback_loop(self):
        old = State(ADB_ENTITY, "playing", {"adb_response": "old"})
        new = State(ADB_ENTITY, "playing", {"adb_response": "new"})
        event = Event("state_changed", {"old_state": old, "new_state": new})
        self.assertFalse(source_changed(event))
        new = State(ADB_ENTITY, "paused", {"adb_response": "new"})
        self.assertTrue(
            source_changed(Event("state_changed", {"old_state": old, "new_state": new}))
        )

    async def test_relevant_source_event_refreshes_immediately(self):
        await self.coordinator.async_config_entry_first_refresh()
        self.coordinator.async_start_listening()
        count = len(self.calls)
        self.hass.states.async_set(
            REMOTE_ENTITY, "on", {"current_activity": "com.netflix.ninja"}
        )
        await self.hass.async_block_till_done()
        self.assertEqual(len(self.calls), count + 1)
        self.assertTrue(self.calls[-1]["command"].endswith('"com.netflix.ninja"'))
        await self.config_entry._async_process_on_unload(self.hass)

    async def test_cover_request_is_opt_in(self):
        with patch.object(CoverLookup, "async_find", new_callable=AsyncMock) as lookup:
            await self.coordinator.async_refresh()
            await self.hass.async_block_till_done()
            lookup.assert_not_awaited()
        self.assertEqual(self.coordinator.cover_status, "disabled")

    async def test_cover_cache_survives_reload_without_another_external_request(self):
        show = {
            "name": "Example Show",
            "webChannel": {"name": "Disney+"},
            "image": {"original": "https://static.tvmaze.com/example.jpg"},
            "url": "https://www.tvmaze.com/shows/123/example",
        }

        async def chunks(size):
            yield json.dumps([{"show": show}]).encode()

        http_response = MagicMock()
        http_response.content.iter_chunked = chunks
        session = MagicMock()
        session.get.return_value.__aenter__.return_value = http_response
        with patch(
            "custom_components.androidtv_media_session.covers.async_get_clientsession",
            return_value=session,
        ):
            first = await CoverLookup(self.hass, "cache_test").async_find(
                "Example Show", "com.disney.disneyplus"
            )
            second = await CoverLookup(self.hass, "cache_test").async_find(
                "Example Show", "com.disney.disneyplus"
            )
        self.assertEqual(first, second)
        self.assertEqual(first.url, "https://static.tvmaze.com/example.jpg")
        session.get.assert_called_once()

    async def test_slow_cover_does_not_block_updates_or_survive_title_change(self):
        self.coordinator = MediaSessionCoordinator(
            self.hass, entry(**{CONF_COVER_LOOKUP: True})
        )
        gate = asyncio.Event()

        async def find(title, app_id):
            await gate.wait()
            return Cover(
                "https://static.tvmaze.com/example.jpg",
                "https://www.tvmaze.com/shows/123/example",
            )

        with patch.object(CoverLookup, "async_find", side_effect=find):
            sample = await asyncio.wait_for(self.coordinator._async_update_data(), 1)
            self.assertEqual(sample.title, "Example Show")
            self.assertEqual(self.coordinator.cover_status, "loading")
            self.reply = response({"state": "idle"})
            sample = await self.coordinator._async_update_data()
            gate.set()
            await asyncio.sleep(0)
            self.assertIsNone(sample.title)
            self.assertIsNone(self.coordinator.cover)

    async def test_player_keeps_backend_episode_type_and_delegates_controls(self):
        await self.coordinator.async_refresh()
        player = MediaSessionPlayer(self.coordinator)
        player.hass = self.hass
        self.assertEqual(player.media_content_type, "tvshow")
        self.assertEqual(player.media_episode, "3")
        self.assertEqual(
            player.extra_state_attributes["media_subtitle"], "S2:F3 Episode 3"
        )
        calls = []

        async def send(call):
            calls.append(call.data)

        self.hass.services.async_register("remote", "send_command", send)
        await player.async_media_pause()
        self.assertEqual(
            calls, [{"entity_id": REMOTE_ENTITY, "command": "MEDIA_PAUSE"}]
        )

    async def test_pause_makes_end_sensor_unavailable_not_stale(self):
        self.coordinator.async_set_updated_data(
            replace(parse_response(response(), ADB_ENTITY, NOW), state="paused")
        )
        end = MediaSessionSensor(self.coordinator, SENSORS[2])
        remaining = MediaSessionSensor(self.coordinator, SENSORS[1])
        self.assertFalse(end.available)
        self.assertIsNone(end.native_value)
        self.assertEqual(remaining.native_value, 2000)

    async def test_ui_form_and_privacy_defaults(self):
        flow = MediaSessionConfigFlow()
        flow.hass = self.hass
        result = await flow.async_step_user()
        self.assertEqual(result["type"], "form")
        values = {key.schema: key.default() for key in options_schema({})}
        self.assertFalse(values[CONF_COVER_LOOKUP])

    async def test_global_frontend_registration_without_lovelace_resources(self):
        http = AsyncMock()
        self.hass.http = http
        with patch(
            "custom_components.androidtv_media_session.add_extra_js_url"
        ) as register:
            self.assertTrue(await async_setup(self.hass, {}))
        http.async_register_static_paths.assert_awaited_once()
        self.assertIn(
            "/androidtv_media_session/more-info.js", register.call_args.args[1]
        )


if __name__ == "__main__":
    unittest.main()
