"""Resolve exact Prime media IDs using public, unauthenticated catalog pages."""

from dataclasses import asdict, dataclass
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen

PRIME_APP = "com.amazon.amazonvideo.livingroom"
CONTENT_ID = re.compile(r"amzn1\.dv\.gti\.[0-9a-fA-F-]{36}")
MAX_PAGE = 3_000_000
CACHE_TTL = 7 * 86400


@dataclass(frozen=True)
class PrimeMetadata:
    """Catalog metadata, distinct from live playback information."""

    content_id: str
    title: str
    source: str
    duration: int | None = None
    image_url: str | None = None


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.og_title = ""
        self.structured: list[str] = []
        self.hydration: list[str] = []
        self._in_title = False
        self._title_done = False
        self._json: list[str] | None = None
        self._hydration: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title" and not self._title_done:
            self._in_title = True
        if tag == "meta" and attributes.get("property") == "og:title":
            self.og_title = attributes.get("content", "")
        if tag == "script" and attributes.get("type") == "application/ld+json":
            self._json = []
        if tag == "script" and attributes.get("id") == "dv-web-page-hydration-data":
            self._hydration = []

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._json is not None:
            self._json.append(data)
        if self._hydration is not None:
            self._hydration.append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title = False
            self._title_done = True
        if tag == "script" and self._json is not None:
            self.structured.append("".join(self._json))
            self._json = None
        if tag == "script" and self._hydration is not None:
            self.hydration.append("".join(self._hydration))
            self._hydration = None


def _exact_records(value, content_id):
    if isinstance(value, dict):
        if value.get("catalogId") == content_id:
            yield value
        for item in value.values():
            yield from _exact_records(item, content_id)
    elif isinstance(value, list):
        for item in value:
            yield from _exact_records(item, content_id)


def _image_url(value) -> str | None:
    if not isinstance(value, str):
        return None
    url = urlparse(value)
    if (
        url.scheme != "https"
        or url.hostname != "m.media-amazon.com"
        or not url.path.startswith("/images/")
        or url.username
        or url.password
    ):
        return None
    return value


def _catalog_duration(value) -> int | None:
    """Only explicitly structured ISO-8601 runtimes, never arbitrary page numbers."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match or not any(match.groups()):
        return None
    seconds = sum(
        int(part or 0) * scale
        for part, scale in zip(match.groups(), (3600, 60, 1), strict=True)
    )
    return seconds if 0 < seconds < 86400 else None


def parse_page(html: str, content_id: str, source: str) -> PrimeMetadata:
    """Parse only the detail page reached via the exact content-ID request."""
    if not CONTENT_ID.fullmatch(content_id):
        raise ValueError("Invalid Prime MediaSession content ID")
    parsed_url = urlparse(source)
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "www.amazon.de"
        or not parsed_url.path.startswith("/gp/video/detail/")
    ):
        raise ValueError("Unexpected Prime detail redirect")
    page = _Page()
    page.feed(html)
    exact = []
    for raw in page.hydration:
        try:
            exact.extend(_exact_records(json.loads(raw), content_id))
        except json.JSONDecodeError:
            continue
    if exact:
        titles = {item["title"] for item in exact if isinstance(item.get("title"), str)}
        if len(titles) != 1:
            raise ValueError("Prime catalog ID has conflicting titles")
        title = titles.pop().replace("\x00", "").strip()
        if not title or len(title) > 255:
            raise ValueError("Prime catalog ID has an invalid title")
        durations = {
            item["duration"]
            for item in exact
            if isinstance(item.get("duration"), int)
            and not isinstance(item["duration"], bool)
            and 0 < item["duration"] < 86400
        }
        if len(durations) > 1:
            raise ValueError("Prime catalog ID has conflicting runtimes")
        image = None
        for item in exact:
            images = item.get("images")
            if isinstance(images, dict):
                image = _image_url(images.get("packshot")) or _image_url(
                    images.get("covershot")
                )
                if image:
                    break
        return PrimeMetadata(
            content_id, title, source, next(iter(durations), None), image
        )
    title = page.og_title or page.title
    title = re.sub(r"^Amazon\.de:\s*", "", title.strip())
    title = re.sub(r"\s*\|\s*Prime Video\s*$", "", title)
    title = re.sub(r"\s+ansehen\s*$", "", title).strip()
    if (
        not title
        or len(title) > 255
        or title in {"Amazon.de", "Prime Video"}
        or any(
            term in title.casefold()
            for term in (
                "robot check",
                "captcha",
                "temporarily unavailable",
                "anmelden",
            )
        )
    ):
        raise ValueError("Prime detail page has no usable movie title")
    duration = None
    candidates = []
    for raw in page.structured:
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            continue
        objects = value if isinstance(value, list) else [value]
        for item in objects:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("mainEntity"), dict):
                item = item["mainEntity"]
            if item.get("@type") in ("Movie", "TVEpisode", "VideoObject"):
                candidates.append(item)
    if len(candidates) == 1:
        item = candidates[0]
        # A recommendations object must not supply a different film's runtime.
        if isinstance(item.get("name"), str) and item["name"].strip() == title:
            duration = _catalog_duration(item.get("duration"))
    return PrimeMetadata(content_id, title, source, duration)


class PrimeLookup:
    """Seven-day positive cache; network failures are never cached as successes."""

    def __init__(self, cache_path: Path) -> None:
        self.cache_path = cache_path

    def find(self, content_id: str) -> PrimeMetadata:
        if not CONTENT_ID.fullmatch(content_id):
            raise ValueError("Invalid Prime MediaSession content ID")
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.cache_path, timeout=10) as cache:
            cache.execute(
                "CREATE TABLE IF NOT EXISTS prime_metadata "
                "(content_id TEXT PRIMARY KEY, expires REAL NOT NULL, "
                "payload TEXT NOT NULL)"
            )
            row = cache.execute(
                "SELECT expires, payload FROM prime_metadata WHERE content_id=?",
                (content_id,),
            ).fetchone()
            if row and row[0] > time.time():
                return PrimeMetadata(**json.loads(row[1]))
        request = Request(
            "https://www.amazon.de/gp/video/detail/" + content_id,
            headers={"Accept-Language": "de-DE,de;q=0.9", "User-Agent": "Mozilla/5.0"},
        )
        with urlopen(request, timeout=15) as response:
            payload = response.read(MAX_PAGE + 1)
            if len(payload) > MAX_PAGE:
                raise ValueError("Prime detail page exceeds size limit")
            source = response.url
            text = payload.decode(response.headers.get_content_charset() or "utf-8")
        result = parse_page(text, content_id, source)
        with sqlite3.connect(self.cache_path, timeout=10) as cache:
            cache.execute(
                "DELETE FROM prime_metadata WHERE expires < ?", (time.time(),)
            )
            cache.execute(
                "INSERT OR REPLACE INTO prime_metadata VALUES (?, ?, ?)",
                (content_id, time.time() + CACHE_TTL, json.dumps(asdict(result))),
            )
        return result
