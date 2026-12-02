"""Validated snapshots, independent of Home Assistant and the transport."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
from typing import Any

from .const import APP_NAMES

PLAYBACK_STATES = frozenset({"playing", "paused", "buffering", "idle"})


@dataclass(frozen=True)
class Snapshot:
    """One complete sample; absent metadata must never inherit an older title."""

    state: str
    sampled_at: datetime
    app_id: str | None = None
    title: str | None = None
    subtitle: str | None = None
    duration: float | None = None
    position: float | None = None
    playback_speed: float = 1
    series_title: str | None = None
    season: int | None = None
    episode: int | None = None
    content_id: str | None = None

    @property
    def app_name(self) -> str | None:
        """Return a friendly name, falling back to the real package name."""
        return APP_NAMES.get(self.app_id, self.app_id)

    @property
    def now_playing(self) -> str:
        """Return a recorder-friendly summary."""
        if self.state == "off":
            return "Off"
        if self.title:
            return f"{self.app_name or 'TV'}: {self.title}"[:255]
        return (self.app_name or "No playback")[:255]

    def remaining(self, now: datetime | None = None) -> float | None:
        """Extrapolate only while playing; pausing freezes the remaining time."""
        if (
            self.state not in {"playing", "paused", "buffering"}
            or self.duration is None
            or self.position is None
        ):
            return None
        elapsed = 0.0
        if self.state == "playing" and now is not None:
            elapsed = max(0, (now - self.sampled_at).total_seconds())
        return max(0, self.duration - self.position - elapsed * self.playback_speed)

    @property
    def end_time(self) -> datetime | None:
        """Estimate the end from the sample, accounting for playback speed."""
        remaining = self.remaining()
        if self.state != "playing" or remaining is None or self.playback_speed <= 0:
            return None
        return self.sampled_at + timedelta(seconds=remaining / self.playback_speed)


def _text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Invalid text field: {key}")
    return value.replace("\x00", "") or None


def _number(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"Invalid numeric field: {key}")
    return float(value)


def _episode_number(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError(f"Invalid episode field: {key}")


def parse_response(response: Any, entity_id: str, sampled_at: datetime) -> Snapshot:
    """Decode a native androidtv.adb_command service response, including failures."""
    if not isinstance(response, dict):
        raise ValueError("ADB returned no service response")
    payload = response.get(entity_id)
    if not isinstance(payload, dict) or not isinstance(
        payload.get("adb_response"), str
    ):
        raise ValueError("ADB returned no text response")
    try:
        data = json.loads(payload["adb_response"])
    except json.JSONDecodeError as err:
        raise ValueError("ADB returned invalid JSON") from err
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("state"), str)
        or data["state"] not in PLAYBACK_STATES
    ):
        raise ValueError("ADB returned an invalid playback state")
    app_id = _text(data, "app_id")
    if data["state"] == "idle":
        return Snapshot(state="idle", app_id=app_id, sampled_at=sampled_at)
    duration = _number(data, "duration")
    position = _number(data, "position")
    speed = _number(data, "playback_speed")
    return Snapshot(
        state=data["state"],
        sampled_at=sampled_at,
        app_id=app_id,
        title=_text(data, "title"),
        subtitle=_text(data, "subtitle"),
        duration=duration if duration else None,
        position=min(position, duration)
        if position is not None and duration
        else position,
        playback_speed=speed if speed is not None else 1,
        series_title=_text(data, "series_title"),
        season=_episode_number(data, "season"),
        episode=_episode_number(data, "episode"),
        content_id=_text(data, "content_id"),
    )
