import asyncio
import json
from pathlib import Path
import unittest

from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

PACKAGE = Path(__file__).resolve().parents[1] / "local_package"


class AdvertisingTimerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HomeAssistant("/tmp/android-tv-local-ad-tests")
        scripts = load_yaml(str(PACKAGE / "integrations/tv_werbetimer.yaml"))["script"]
        self.start = Script(
            self.hass,
            cv.SCRIPT_SCHEMA(scripts["android_tv_werbetimer"]["sequence"]),
            "Werbetimer",
            "test",
        )
        self.restore = Script(
            self.hass,
            cv.SCRIPT_SCHEMA(scripts["android_tv_werbetimer_zurueck"]["sequence"]),
            "Restore",
            "test",
        )
        self.calls = []
        self.channel = {
            "app_id": "com.tcl.tv",
            "delivery_type": "TYPE_DVB_S",
            "channel_id": 245,
            "channel_name": "Das Erste HD",
        }
        self.tune_response = "Status: ok"
        self.mute_works = True
        self.mute_delay = 0
        self.notifications_work = True
        self.hass.states.async_set(
            "remote.android_tv", "on", {"current_activity": "com.tcl.tv"}
        )
        self.hass.states.async_set(
            "media_player.android_tv_adb",
            "idle",
            {"is_volume_muted": False},
        )
        self.hass.states.async_set("input_text.android_tv_werbetimer", "")
        self.hass.states.async_set("timer.android_tv_werbetimer", "idle")
        self.hass.states.async_set(
            "sensor.android_tv_medien", "playing", {"channel_id": 245}
        )

        async def service(call):
            self.calls.append((call.domain + "." + call.service, dict(call.data)))
            if call.domain == "androidtv":
                command = call.data["command"]
                result = (
                    self.tune_response
                    if command.startswith("am start")
                    else json.dumps(self.channel)
                )
                if command.startswith("am start") and result == "Status: ok":
                    self.hass.states.async_set(
                        "sensor.android_tv_medien",
                        "playing",
                        {"channel_id": 245, "sampled_at": dt_util.utcnow().isoformat()},
                    )
                return {"media_player.android_tv_adb": {"adb_response": result}}
            if call.domain == "input_text":
                self.hass.states.async_set(
                    "input_text.android_tv_werbetimer", call.data["value"]
                )
            elif call.domain == "timer":
                self.hass.states.async_set(
                    "timer.android_tv_werbetimer",
                    "active" if call.service == "start" else "idle",
                )
            elif call.domain == "media_player" and self.mute_works:

                async def apply_mute():
                    if self.mute_delay:
                        await asyncio.sleep(self.mute_delay)
                    self.hass.states.async_set(
                        "media_player.android_tv_adb",
                        "idle",
                        {"is_volume_muted": call.data["is_volume_muted"]},
                    )

                if self.mute_delay:
                    self.hass.async_create_task(apply_mute())
                else:
                    await apply_mute()
            elif call.domain == "script":
                await self.restore.async_run(context=call.context)
            elif call.domain == "nfandroidtv" and not self.notifications_work:
                raise HomeAssistantError("Notification offline")

        for domain, action in (
            ("input_text", "set_value"),
            ("timer", "start"),
            ("timer", "cancel"),
            ("homeassistant", "update_entity"),
            ("media_player", "volume_mute"),
            ("nfandroidtv", "send_message"),
            ("script", "android_tv_werbetimer_zurueck"),
            ("system_log", "write"),
        ):
            self.hass.services.async_register(domain, action, service)
        self.hass.services.async_register(
            "androidtv",
            "adb_command",
            service,
            supports_response=SupportsResponse.ONLY,
        )

    async def asyncTearDown(self):
        await self.hass.async_stop()

    async def run_start(self):
        await self.start.async_run(context=Context())

    async def run_restore(self):
        await self.restore.async_run(context=Context())

    def saved(self):
        return json.loads(
            self.hass.states.get("input_text.android_tv_werbetimer").state
        )

    async def test_start_saves_real_channel_mutes_and_arms_seven_minutes(self):
        await self.run_start()
        self.assertEqual(self.saved()["channel_id"], 245)
        self.assertIs(self.saved()["muted"], False)
        self.assertAlmostEqual(
            self.saved()["ends"] - dt_util.utcnow().timestamp(), 420, delta=2
        )
        self.assertIn(
            (
                "timer.start",
                {"entity_id": ["timer.android_tv_werbetimer"], "duration": "00:07:00"},
            ),
            self.calls,
        )
        self.assertIs(
            self.hass.states.get("media_player.android_tv_adb").attributes[
                "is_volume_muted"
            ],
            True,
        )

    async def test_streaming_and_unknown_mute_do_not_start_timer(self):
        satellite = dict(self.channel)
        for channel, muted in (
            ({"app_id": "com.netflix.ninja"}, False),
            ({**satellite, "delivery_type": "TYPE_DVB_T"}, False),
            (satellite, None),
        ):
            self.channel = channel
            self.hass.states.async_set(
                "media_player.android_tv_adb",
                "idle",
                {"is_volume_muted": muted},
            )
            await self.run_start()
            self.assertFalse(any(name == "timer.start" for name, _ in self.calls))

    async def test_second_press_restores_without_overwriting_saved_channel(self):
        await self.run_start()
        self.channel["channel_id"] = 246
        await self.run_start()
        commands = [
            data["command"]
            for name, data in self.calls
            if name == "androidtv.adb_command"
        ]
        self.assertIn("content://android.media.tv/channel/245", commands[-1])
        self.assertEqual(
            self.hass.states.get("input_text.android_tv_werbetimer").state, ""
        )
        self.assertIs(
            self.hass.states.get("media_player.android_tv_adb").attributes[
                "is_volume_muted"
            ],
            False,
        )

    async def test_originally_muted_tv_remains_muted_after_return(self):
        self.hass.states.async_set(
            "media_player.android_tv_adb", "idle", {"is_volume_muted": True}
        )
        await self.run_start()
        await self.run_restore()
        self.assertIs(
            self.hass.states.get("media_player.android_tv_adb").attributes[
                "is_volume_muted"
            ],
            True,
        )

    async def test_delayed_android_mute_readback_does_not_report_false_failure(self):
        self.mute_delay = 0.05
        await self.run_start()
        await self.run_restore()
        self.assertEqual(
            self.hass.states.get("input_text.android_tv_werbetimer").state, ""
        )

    async def test_notification_failure_does_not_prevent_start_or_return(self):
        self.notifications_work = False
        await self.run_start()
        await self.run_restore()
        self.assertEqual(
            self.hass.states.get("input_text.android_tv_werbetimer").state, ""
        )

    async def test_failed_tuning_preserves_snapshot_and_does_not_unmute(self):
        await self.run_start()
        self.tune_response = "Error: no activity"
        await self.run_restore()
        self.assertEqual(self.saved()["channel_id"], 245)
        self.assertIs(
            self.hass.states.get("media_player.android_tv_adb").attributes[
                "is_volume_muted"
            ],
            True,
        )

    async def test_off_tv_is_not_woken_by_expiring_timer(self):
        await self.run_start()
        self.calls.clear()
        self.hass.states.async_set("remote.android_tv", "off")
        await self.run_restore()
        self.assertFalse(any(name == "androidtv.adb_command" for name, _ in self.calls))
        self.assertEqual(
            self.hass.states.get("input_text.android_tv_werbetimer").state, ""
        )

    async def test_overdue_recovery_only_runs_for_expired_saved_timer(self):
        package = load_yaml(str(PACKAGE / "integrations/tv_werbetimer.yaml"))
        guard = Template(
            package["automation"][0]["conditions"][0]["value_template"], self.hass
        )
        self.assertIs(guard.async_render(), False)
        await self.run_start()
        self.assertIs(guard.async_render(), False)
        saved = self.saved()
        saved["ends"] = dt_util.utcnow().timestamp() - 10
        self.hass.states.async_set(
            "input_text.android_tv_werbetimer", json.dumps(saved)
        )
        self.assertIs(guard.async_render(), True)
