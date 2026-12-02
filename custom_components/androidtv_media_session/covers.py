"""Opt-in TVmaze series covers, cached independently of playback polling."""

from dataclasses import dataclass
import hashlib
import json
import re
import time
from typing import Any
import unicodedata
from urllib.parse import urlparse

from aiohttp import ClientTimeout

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .const import APP_NAMES, DOMAIN

CACHE_TTL = 86400
MAX_RESPONSE = 2_000_000


@dataclass(frozen=True)
class Cover:
    """A public TVmaze image and its attribution."""

    url: str
    source: str


def normalize(title: str) -> str:
    """Match exact normalized titles instead of guessing from search ranking."""
    return re.sub(r"\W+", " ", unicodedata.normalize("NFKC", title).casefold()).strip()


def select_show(
    results: list[dict[str, Any]], title: str, app_id: str | None
) -> dict[str, Any] | None:
    """Prefer one exact platform match; refuse ambiguous search results."""
    matches = [
        item["show"]
        for item in results
        if isinstance(item, dict)
        and isinstance(item.get("show"), dict)
        and isinstance(item["show"].get("name"), str)
        and normalize(item["show"]["name"]) == normalize(title)
    ]
    platform = APP_NAMES.get(app_id)
    preferred = [
        show
        for show in matches
        if platform and (show.get("webChannel") or {}).get("name") == platform
    ]
    if len(preferred) == 1:
        return preferred[0]
    return matches[0] if len(matches) == 1 else None


def _cover_from_show(show: dict[str, Any] | None) -> Cover | None:
    if not show or not show.get("image"):
        return None
    image = show["image"]
    if not isinstance(image, dict):
        raise ValueError("TVmaze returned invalid image metadata")
    url = image.get("original") or image.get("medium")
    source = show.get("url")
    if not isinstance(url, str) or not isinstance(source, str):
        raise ValueError("TVmaze returned invalid cover metadata")
    if (
        urlparse(url).scheme != "https"
        or urlparse(url).hostname != "static.tvmaze.com"
        or urlparse(source).scheme != "https"
        or urlparse(source).hostname != "www.tvmaze.com"
    ):
        raise ValueError("TVmaze returned an unexpected cover host")
    return Cover(url, source)


class CoverLookup:
    """Persist successful and negative searches for one day, at most 128 entries."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry_id}.covers"
        )
        self._cache: dict[str, Any] | None = None

    async def async_find(self, title: str, app_id: str | None) -> Cover | None:
        """Only this explicitly enabled method sends a title outside the LAN."""
        if not title.strip() or len(title) > 500:
            raise ValueError("Invalid title for cover lookup")
        if self._cache is None:
            self._cache = await self._store.async_load() or {}
        key = hashlib.sha256(f"{app_id}:{normalize(title)}".encode()).hexdigest()
        now = time.time()
        cached = self._cache.get(key)
        if cached and cached["expires"] > now:
            return _cover_from_show(cached["show"])
        session = async_get_clientsession(self.hass)
        async with session.get(
            "https://api.tvmaze.com/search/shows",
            params={"q": title},
            timeout=ClientTimeout(total=10),
            allow_redirects=False,
        ) as response:
            response.raise_for_status()
            payload = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                payload.extend(chunk)
                if len(payload) > MAX_RESPONSE:
                    raise ValueError("TVmaze response exceeds size limit")
        results = json.loads(payload)
        if not isinstance(results, list):
            raise ValueError("TVmaze returned an invalid search result")
        show = select_show(results, title, app_id)
        cover = _cover_from_show(show)
        self._cache = {k: v for k, v in self._cache.items() if v["expires"] > now}
        self._cache[key] = {"expires": now + CACHE_TTL, "show": show}
        self._cache = dict(list(self._cache.items())[-128:])
        await self._store.async_save(self._cache)
        return cover
