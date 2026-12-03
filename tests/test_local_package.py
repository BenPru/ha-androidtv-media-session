from datetime import timedelta
from pathlib import Path
import unittest

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

PACKAGE = Path(__file__).resolve().parents[1] / "local_package"


class TelevisionTemplatesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HomeAssistant("/tmp/android-tv-local-template-tests")
        package = load_yaml(str(PACKAGE / "integrations/android_tv.yaml"))
        self.refresh_guard = package["automation"][0]["conditions"][0]["value_template"]
        blocks = package["template"]
        self.cover_guard = package["automation"][1]["actions"][1]["if"]
        self.cover_movie = package["automation"][1]["actions"][0]["variables"][
            "is_movie"
        ]
        sequence = package["automation"][0]["actions"][1]["choose"][1]["sequence"]
        self.adb_variables = sequence[1]["variables"]
        self.adb_error = sequence[2]["else"][0]["data"]["message"]
        player_block = next(block for block in blocks if "media_player" in block)
        self.player = player_block["media_player"][0]
        self.current, self.remaining, self.end = player_block["sensor"]
        self.prime_enrichment = sequence[2]["then"][0]["variables"]["tv_data"]
        self.command = load_yaml(str(PACKAGE / "android_tv_media/command.yaml"))
        self.reconnect = next(
            item
            for item in package["automation"]
            if item["id"] == "android_tv_adb_wiederverbinden"
        )
        self.remote_reconnect = next(
            item
            for item in package["automation"]
            if item["id"] == "android_tv_remote_wiederverbinden"
        )
        self.off = next(block for block in blocks if "binary_sensor" in block)[
            "binary_sensor"
        ][0]
        self.notifications = load_yaml(
            str(PACKAGE / "integrations/tv_notifications.yaml")
        )["automation"][0]
        self.timer_start = next(
            item
            for item in load_yaml(str(PACKAGE / "integrations/tv_timer.yaml"))[
                "automation"
            ]
            if item.get("id") == "android_tv_timer_started"
        )
        self.hass.states.async_set("remote.android_tv", "on")
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"sampled_at": dt_util.utcnow().isoformat()},
        )

    async def asyncTearDown(self):
        await self.hass.async_stop()

    def render(self, template):
        return Template(template, self.hass).async_render()

    def set_player(self, state, duration=3090, position=750, age=10):
        self.hass.states.async_set(
            "media_player.android_tv",
            state,
            {
                "media_duration": duration,
                "media_position": position,
                "media_position_updated_at": dt_util.utcnow() - timedelta(seconds=age),
                "playback_speed": 1,
            },
        )

    async def test_safety_poll_does_not_restart_an_inflight_event_query(self):
        guard = Template(self.refresh_guard, self.hass)
        for trigger, running, expected in (
            ({"id": "safety_poll"}, 0, True),
            ({"id": "safety_poll"}, 1, False),
            ({"id": "app_changed"}, 1, True),
            ({"platform": None}, 1, True),
        ):
            self.assertIs(
                guard.async_render(
                    {"trigger": trigger, "this": {"attributes": {"current": running}}}
                ),
                expected,
            )

    async def test_playing_extrapolates_remaining(self):
        self.set_player("playing")
        self.assertTrue(self.render(self.remaining["availability"]))
        self.assertAlmostEqual(self.render(self.remaining["state"]), 2330, delta=1)

    async def test_pause_freezes_remaining_and_removes_end_time(self):
        self.set_player("paused", age=600)
        self.assertEqual(self.render(self.remaining["state"]), 2340)
        self.hass.states.async_set("sensor.android_tv_restlaufzeit", "2340")
        self.assertFalse(self.render(self.end["availability"]))

    async def test_missing_duration_and_idle_do_not_show_old_remaining(self):
        self.set_player("playing", duration=None)
        self.assertFalse(self.render(self.remaining["availability"]))
        self.assertIsNone(self.render(self.remaining["state"]))
        self.set_player("idle")
        self.assertFalse(self.render(self.remaining["availability"]))

    async def test_remaining_is_never_negative(self):
        self.set_player("playing", duration=10, position=9, age=20)
        self.assertEqual(self.render(self.remaining["state"]), 0)

    async def test_expired_metadata_does_not_make_online_tv_unavailable(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"sampled_at": (dt_util.utcnow() - timedelta(seconds=120)).isoformat()},
        )
        self.assertTrue(self.render(self.player["availability"]))
        self.assertEqual(self.render(self.player["state"]), "on")
        self.hass.states.async_set("remote.android_tv", "off")
        self.assertTrue(self.render(self.player["availability"]))
        self.assertEqual(self.render(self.player["state"]), "off")

    async def test_missing_metadata_while_connecting_keeps_power_controls(self):
        self.hass.states.async_set("sensor.android_tv_medien", "unavailable")
        self.hass.states.async_set("media_player.android_tv_adb", "unavailable")
        self.assertTrue(self.render(self.player["availability"]))
        self.assertEqual(self.render(self.player["state"]), "on")
        self.hass.states.async_set("remote.android_tv", "unavailable")
        self.assertFalse(self.render(self.player["availability"]))
        self.hass.states.async_set("media_player.android_tv_adb", "idle")
        self.assertTrue(self.render(self.player["availability"]))
        self.assertEqual(self.render(self.player["state"]), "on")

    async def test_standby_power_is_off_but_network_failure_is_not(self):
        self.hass.states.async_set("remote.android_tv", "unavailable")
        self.hass.states.async_set("switch.android_tv_power", "on")
        for watts in ("0", "3", "7", "8"):
            self.hass.states.async_set("sensor.android_tv_power", watts)
            self.assertTrue(self.render(self.off["availability"]))
            self.assertTrue(self.render(self.off["state"]))
        for watts in ("-1", "unknown", "unavailable", "48"):
            self.hass.states.async_set("sensor.android_tv_power", watts)
            self.assertFalse(self.render(self.off["state"]))
        self.hass.states.async_set("sensor.android_tv_power", "3")
        self.hass.states.async_set("remote.android_tv", "on")
        self.assertFalse(self.render(self.off["state"]))
        self.hass.states.async_set("switch.android_tv_power", "off")
        self.assertTrue(self.render(self.off["state"]))
        self.hass.states.async_set("remote.android_tv", "unavailable")
        self.hass.states.async_set("binary_sensor.android_tv_ausgeschaltet", "on")
        self.assertTrue(self.render(self.player["availability"]))
        self.assertEqual(self.render(self.player["state"]), "off")

    async def test_wrong_app_metadata_is_not_shown_as_playing(self):
        self.hass.states.async_set(
            "remote.android_tv", "on", {"current_activity": "com.disney.disneyplus"}
        )
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"sampled_at": dt_util.utcnow().isoformat(), "app_id": "com.tcl.tv"},
        )
        self.assertEqual(self.render(self.player["state"]), "on")

    async def test_remote_backoff_recovery_requires_operating_power_and_cooldown(self):
        guard = self.remote_reconnect["conditions"][0]["value_template"]
        template = Template(guard, self.hass)
        variables = {"this": {"attributes": {"last_triggered": None}}}
        self.hass.states.async_set("remote.android_tv", "unavailable")
        self.hass.states.async_set("switch.android_tv_power", "on")
        for watts, expected in (("3", False), ("unknown", False), ("48", True)):
            self.hass.states.async_set("sensor.android_tv_power", watts)
            self.assertIs(template.async_render(variables), expected)
        self.hass.states.async_set("remote.android_tv", "on")
        self.assertFalse(template.async_render(variables))
        self.hass.states.async_set("remote.android_tv", "unavailable")
        variables["this"]["attributes"]["last_triggered"] = dt_util.utcnow()
        self.assertFalse(template.async_render(variables))

    async def test_timer_shorter_than_warning_lead_still_schedules_warning(self):
        template = self.timer_start["action"][1]["data"]["duration"]
        for seconds, expected in ((30, 1), (60, 1), (180, 1), (600, 419)):
            self.hass.states.async_set(
                "timer.tv_off_timer",
                "active",
                {
                    "finishes_at": (
                        dt_util.utcnow() + timedelta(seconds=seconds)
                    ).isoformat()
                },
            )
            self.assertAlmostEqual(self.render(template), expected, delta=1)

    async def test_notification_startup_requires_both_connections(self):
        guard = Template(
            self.notifications["conditions"][0]["value_template"], self.hass
        )
        variables = {"this": {"attributes": {"last_triggered": None}}}
        self.hass.states.async_set("media_player.android_tv_adb", "idle")
        self.assertTrue(guard.async_render(variables))
        self.hass.states.async_set("media_player.android_tv_adb", "unavailable")
        self.assertFalse(guard.async_render(variables))
        self.hass.states.async_set("media_player.android_tv_adb", "idle")
        self.hass.states.async_set("remote.android_tv", "off")
        self.assertFalse(guard.async_render(variables))

    async def test_notification_launch_failure_is_not_reported_as_success(self):
        actions = self.notifications["actions"]
        payload = next(
            action["variables"]["launch_payload"]
            for action in actions
            if "launch_payload" in action.get("variables", {})
        )
        failure = next(
            action["if"]
            for action in actions
            if "launch_payload" in action.get("if", "")
        )
        for response, failed in (
            (None, True),
            ({}, True),
            ({"media_player.android_tv_adb": None}, True),
            (
                {"media_player.android_tv_adb": {"adb_response": "Error: no activity"}},
                True,
            ),
            (
                {"media_player.android_tv_adb": {"adb_response": "Status: ok"}},
                False,
            ),
        ):
            result = Template(payload, self.hass).async_render(
                {"launch_result": response}
            )
            self.assertIs(
                Template(failure, self.hass).async_render({"launch_payload": result}),
                failed,
            )

    async def test_power_button_wakes_connected_standby_without_magic_packet(self):
        calls = []

        async def turn_on(call):
            calls.append(call.domain + "." + call.service)
            self.hass.states.async_set("remote.android_tv", "on")

        self.hass.services.async_register("remote", "turn_on", turn_on)
        self.hass.states.async_set("remote.android_tv", "off")
        script = Script(
            self.hass, cv.SCRIPT_SCHEMA(self.player["turn_on"]), "TV on", "test"
        )
        await script.async_run(context=Context())
        self.assertEqual(calls, ["remote.turn_on"])

    async def test_power_button_reconnects_unavailable_remote_before_sending_power(
        self,
    ):
        calls = []

        async def service(call):
            calls.append(call.domain + "." + call.service)
            if call.domain == "homeassistant":
                self.hass.states.async_set("remote.android_tv", "off")
            elif call.domain == "remote":
                self.hass.states.async_set("remote.android_tv", "on")

        for domain, action in (
            ("wake_on_lan", "send_magic_packet"),
            ("homeassistant", "reload_config_entry"),
            ("remote", "turn_on"),
        ):
            self.hass.services.async_register(domain, action, service)
        self.hass.states.async_set("remote.android_tv", "unavailable")
        script = Script(
            self.hass, cv.SCRIPT_SCHEMA(self.player["turn_on"]), "TV on", "test"
        )
        await script.async_run(context=Context())
        self.assertEqual(
            calls,
            ["wake_on_lan.send_magic_packet"] * 3
            + ["homeassistant.reload_config_entry", "remote.turn_on"],
        )

    async def test_no_metadata_clears_player_fields(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "idle",
            {"sampled_at": dt_util.utcnow().isoformat()},
        )
        for field in (
            "media_title",
            "media_duration",
            "media_position",
            "media_episode",
        ):
            self.assertIsNone(self.render(self.player[field]), field)

    async def test_foreground_argument_is_restricted_to_package_names(self):
        self.hass.states.async_set(
            "remote.android_tv",
            "on",
            {"current_activity": "com.disney.disneyplus"},
        )
        self.assertIn(
            'MediaSessionMetadata "com.disney.disneyplus"', self.render(self.command)
        )
        self.hass.states.async_set(
            "remote.android_tv",
            "on",
            {"current_activity": 'bad"; unexpected_command; "'},
        )
        command = self.render(self.command)
        self.assertNotIn("unexpected_command", command)
        self.assertIn('MediaSessionMetadata ""', command)

    async def test_satellite_epg_fields_and_source_changes(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {
                "app_id": "com.tcl.tv",
                "delivery_type": "TYPE_DVB_S",
                "media_title": "Example programme",
                "media_subtitle": "Das Erste HD",
                "channel_name": "Das Erste HD",
                "channel_number": "1",
                "program_start": 1796253900,
                "program_end": 1796259480,
                "epg_status": "matched",
            },
        )
        self.assertEqual(self.render(self.player["app_name"]), "Satellit")
        self.assertEqual(self.render(self.player["media_channel"]), "Das Erste HD")
        self.assertEqual(
            self.render(self.player["attributes"]["program_end"]),
            "2026-12-03T00:58:00+00:00",
        )
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"app_id": "com.netflix.ninja"},
        )
        self.assertEqual(self.render(self.player["app_name"]), "Netflix")
        self.assertIsNone(self.render(self.player["media_channel"]))
        for field in ("program_start", "program_end", "epg_status"):
            self.assertIsNone(self.render(self.player["attributes"][field]), field)

    async def test_tuner_without_epg_does_not_invent_times(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {
                "app_id": "com.tcl.tv",
                "delivery_type": "TYPE_DVB_S2",
                "media_title": "Example channel",
                "channel_name": "Example channel",
                "epg_status": "no_program",
            },
        )
        self.assertEqual(self.render(self.player["app_name"]), "Satellit")
        self.assertEqual(self.render(self.player["media_title"]), "Example channel")
        for field in ("media_duration", "media_position"):
            self.assertIsNone(self.render(self.player[field]), field)

    async def test_next_previous_change_channels_only_for_live_tuner(self):
        next_guard = self.player["media_next_track"][0]["if"]
        previous_guard = self.player["media_previous_track"][0]["if"]
        self.hass.states.async_set(
            "remote.android_tv", "on", {"current_activity": "com.tcl.tv"}
        )
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"tv_input_id": "com.tcl.tvinput/.TunerInputService/HW2"},
        )
        self.assertIs(self.render(next_guard), True)
        self.assertIs(self.render(previous_guard), True)
        self.assertIs(self.render(self.player["media_pause"][0]["if"]), True)
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "idle",
            {"tv_input_id": "com.tcl.tvinput/.TvPassThroughService/HW15"},
        )
        self.assertIs(self.render(next_guard), False)
        self.assertIs(self.render(previous_guard), False)
        self.hass.states.async_set(
            "remote.android_tv", "on", {"current_activity": "com.netflix.ninja"}
        )
        self.assertIs(self.render(next_guard), False)
        self.assertIs(self.render(self.player["media_pause"][0]["if"]), False)

    async def test_sender_image_is_not_reused_for_another_channel(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {
                "app_id": "com.tcl.tv",
                "media_title": "Nachrichten",
                "channel_name": "ZDF HD",
            },
        )
        attributes = {
            "app_id": "com.tcl.tv",
            "title": "Nachrichten",
            "channel_name": "Das Erste HD",
            "image_url": "/local/example.png",
            "source": "https://github.com/tv-logo/tv-logos",
        }
        self.hass.states.async_set("sensor.android_tv_cover", "matched", attributes)
        self.assertIsNone(self.render(self.player["media_image_url"]))
        attributes["channel_name"] = "ZDF HD"
        self.hass.states.async_set("sensor.android_tv_cover", "matched", attributes)
        self.assertEqual(
            self.render(self.player["media_image_url"]),
            "http://127.0.0.1:8123/local/example.png",
        )

    async def test_epg_remaining_uses_fixed_broadcast_end_not_poll_latency(self):
        end = (dt_util.utcnow() + timedelta(seconds=600)).isoformat()
        self.hass.states.async_set(
            "media_player.android_tv",
            "playing",
            {"media_duration": 5580, "media_position": 100, "program_end": end},
        )
        self.assertAlmostEqual(self.render(self.remaining["state"]), 600, delta=1)
        self.assertEqual(self.render(self.end["state"]), end)

    async def test_current_media_text_and_off_state(self):
        self.hass.states.async_set(
            "media_player.android_tv",
            "playing",
            {"app_name": "Disney+", "media_title": "Rivals"},
        )
        self.assertEqual(self.render(self.current["state"]), "Disney+: Rivals")
        self.hass.states.async_set("media_player.android_tv", "off")
        self.assertEqual(self.render(self.current["state"]), "Aus")

    async def test_cover_is_only_used_for_matching_title_and_app(self):
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"media_title": "Rivals", "app_id": "com.disney.disneyplus"},
        )
        attributes = {
            "title": "Rivals",
            "app_id": "com.disney.disneyplus",
            "image_url": "/local/example.jpg",
        }
        self.hass.states.async_set("sensor.android_tv_cover", "matched", attributes)
        self.assertEqual(
            self.render(self.player["media_image_url"]),
            "http://127.0.0.1:8123/local/example.jpg",
        )
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {
                "media_title": "Rivals",
                "app_id": "com.disney.disneyplus",
                "metadata_source": "Android TV EPG",
            },
        )
        attributes["source"] = "https://www.tvmaze.com/shows/123"
        self.hass.states.async_set("sensor.android_tv_cover", "matched", attributes)
        self.assertEqual(
            self.render(self.player["attributes"]["media_image_source"]),
            "https://www.tvmaze.com/shows/123",
        )
        attributes["title"] = "Another title"
        self.hass.states.async_set("sensor.android_tv_cover", "matched", attributes)
        self.assertIsNone(self.render(self.player["media_image_url"]))

    async def test_cover_lookup_guard_returns_boolean_for_titles(self):
        guard = Template(self.cover_guard, self.hass)
        self.assertIs(guard.async_render({"title": "Rivals"}), True)
        self.assertIs(guard.async_render({"title": None}), False)

    async def test_disney_movie_artwork_is_not_used_for_series_episodes(self):
        template = Template(self.cover_movie, self.hass)
        variables = {"app_id": "com.disney.disneyplus"}
        self.assertIs(template.async_render(variables), True)
        self.hass.states.async_set(
            "sensor.android_tv_medien",
            "playing",
            {"media_season": "2", "media_subtitle": "S2:F3 Episode 3"},
        )
        self.assertIs(template.async_render(variables), False)
        self.assertIs(template.async_render({"app_id": "com.tcl.tv"}), False)

    async def test_missing_adb_response_does_not_abort_error_handling(self):
        for response in (
            None,
            {},
            {"media_player.android_tv_adb": None},
            {"media_player.android_tv_adb": {}},
            {"media_player.android_tv_adb": {"adb_response": None}},
            {"media_player.android_tv_adb": {"adb_response": "invalid JSON"}},
        ):
            with self.subTest(response=response):
                variables = {"adb_result": response}
                for name, template in self.adb_variables.items():
                    variables[name] = Template(template, self.hass).async_render(
                        variables
                    )
                self.assertIsNone(variables["parsed"])
                message = Template(self.adb_error, self.hass).async_render(variables)
                self.assertIn("ADB-Medienabfrage fehlgeschlagen:", message)

    async def test_adb_reconnect_cooldown_allows_initial_and_delayed_retry(self):
        guard = Template(self.reconnect["conditions"][2]["value_template"], self.hass)
        for last_triggered, expected in (
            (None, True),
            (dt_util.utcnow() - timedelta(seconds=5), False),
            (dt_util.utcnow() - timedelta(seconds=65), True),
        ):
            result = guard.async_render(
                {"this": {"attributes": {"last_triggered": last_triggered}}}
            )
            self.assertIs(result, expected)

    async def test_valid_adb_response_is_preserved(self):
        variables = {
            "adb_result": {
                "media_player.android_tv_adb": {
                    "adb_response": '{"state":"playing","media_duration":3090}'
                }
            }
        }
        for name, template in self.adb_variables.items():
            variables[name] = Template(template, self.hass).async_render(variables)
        self.assertEqual(
            variables["parsed"], {"state": "playing", "media_duration": 3090}
        )

    async def test_prime_catalog_is_only_applied_to_the_exact_current_id(self):
        parsed = {
            "state": "playing",
            "app_id": "com.amazon.amazonvideo.livingroom",
            "content_id": "example-id",
            "title": "",
            "position": 100,
        }
        self.hass.states.async_set(
            "sensor.android_tv_prime",
            "matched",
            {
                "content_id": "example-id",
                "title": "Example Movie",
                "duration": 5400,
                "source": "https://www.amazon.de/gp/video/detail/EXAMPLE",
            },
        )
        template = Template(self.prime_enrichment, self.hass)
        result = template.async_render({"parsed": parsed})
        self.assertEqual(result["title"], "Example Movie")
        self.assertEqual(result["duration"], 5400)
        self.assertEqual(result["position"], 100)
        for values in (
            {"content_id": "different-id"},
            {"app_id": "com.netflix.ninja"},
            {"state": "idle"},
        ):
            other = {**parsed, **values}
            self.assertEqual(template.async_render({"parsed": other}), other)


if __name__ == "__main__":
    unittest.main(verbosity=2)
