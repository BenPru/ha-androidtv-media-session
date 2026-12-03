import base64
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

DIRECTORY = Path(__file__).parent
PLATFORMS = {
    "com.disney.disneyplus": "Disney+",
    "com.netflix.ninja": "Netflix",
    "com.amazon.amazonvideo.livingroom": "Prime Video",
}
CHANNEL_LOGOS = {
    "das erste": "das-erste-de.png",
    "das erste hd": "das-erste-de.png",
    "zdf": "zdf-de.png",
    "zdf hd": "zdf-de.png",
    "zdfinfo": "zdf-info-de.png",
    "zdfinfo hd": "zdf-info-de.png",
    "zdfneo": "zdf-neo-de.png",
    "zdfneo hd": "zdf-neo-de.png",
}


def normalize(title):
    return re.sub(r"\W+", " ", unicodedata.normalize("NFKC", title).casefold()).strip()


def select_show(results, title, app_id):
    matches = [
        item["show"]
        for item in results
        if normalize(item["show"]["name"]) == normalize(title)
    ]
    platform = PLATFORMS.get(app_id)
    preferred = [
        show
        for show in matches
        if platform and (show.get("webChannel") or {}).get("name") == platform
    ]
    if len(preferred) == 1:
        return preferred[0]
    return matches[0] if len(matches) == 1 else None


def fetch(url, limit):
    request = urllib.request.Request(
        url, headers={"User-Agent": "HomeAssistant-AndroidTV-Covers/1.0"}
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Coverdienst-Antwort ist zu gross")
        return data, response.headers.get_content_type()


def programme_key(title):
    title = re.sub(r"\s*\(Audiodeskription\)\s*$", "", title, flags=re.IGNORECASE)
    return sorted(normalize(part) for part in re.split(r"\s+[-\u2013\u2014]\s+", title))


def select_ard_artwork(teasers, title):
    matches = {}
    for teaser in teasers:
        candidate = teaser.get("longTitle")
        if not isinstance(candidate, str) or programme_key(candidate) != programme_key(
            title
        ):
            continue
        image = ((teaser.get("images") or {}).get("aspect16x9") or {}).get("src")
        if not image:
            continue
        parsed = urllib.parse.urlparse(image)
        if parsed.scheme != "https" or parsed.hostname != "api.ardmediathek.de":
            raise ValueError("Unerwarteter ARD-Bildhost")
        image = image.replace("{width}", "960")
        matches[image] = {
            "image_url": image,
            "source": "https://www.ardmediathek.de/",
        }
    return next(iter(matches.values())) if len(matches) == 1 else None


def find_ard_artwork(title):
    parts = re.split(r"\s+[-\u2013\u2014]\s+", title)
    payload, _ = fetch(
        "https://page.ardmediathek.de/page-gateway/widgets/ard/search/vod?"
        + urllib.parse.urlencode(
            {"searchString": f'"{parts[-1]}"', "pageNumber": 0, "pageSize": 24}
        ),
        4_000_000,
    )
    return select_ard_artwork(json.loads(payload).get("teasers", []), title)


def select_movie_artwork(summary, title):
    candidate = re.sub(
        r"\s+\((?:\d{4}\s+)?film\)$", "", summary.get("title", ""), flags=re.IGNORECASE
    )
    if (
        summary.get("type") != "standard"
        or normalize(candidate) != normalize(title)
        or not re.search(r"\bfilm\b", summary.get("description", ""), re.IGNORECASE)
    ):
        return None
    image = (summary.get("originalimage") or summary.get("thumbnail") or {}).get(
        "source"
    )
    if not image:
        return None
    parsed = urllib.parse.urlparse(image)
    if parsed.scheme != "https" or parsed.hostname != "upload.wikimedia.org":
        raise ValueError("Unerwarteter Wikipedia-Bildhost")
    source = ((summary.get("content_urls") or {}).get("desktop") or {}).get("page")
    if not source or not source.startswith("https://en.wikipedia.org/wiki/"):
        raise ValueError("Unerwartete Wikipedia-Filmquelle")
    return {
        "image_url": parsed._replace(query="", fragment="").geturl(),
        "source": source,
    }


def find_movie_artwork(title):
    for candidate in (title, title + " (film)"):
        try:
            payload, _ = fetch(
                "https://en.wikipedia.org/api/rest_v1/page/summary/"
                + urllib.parse.quote(candidate.replace(" ", "_"), safe=""),
                1_000_000,
            )
        except urllib.error.HTTPError as error:
            if error.code == 404:
                continue
            raise
        artwork = select_movie_artwork(json.loads(payload), title)
        if artwork:
            return artwork
    return None


def find_cover(title, app_id, directory=DIRECTORY, channel_name=None, is_movie=False):
    identity = f"{app_id}:{normalize(title)}"
    if app_id == "com.tcl.tv":
        identity += f":ard-v1:{channel_name}"
    if is_movie:
        identity += ":movie-v1"
    key = hashlib.sha256(identity.encode()).hexdigest()[:24]
    now = time.time()
    with sqlite3.connect(directory / "covers.sqlite3", timeout=10) as cache:
        cache.execute(
            "CREATE TABLE IF NOT EXISTS covers "
            "(cache_key TEXT PRIMARY KEY, expires REAL NOT NULL, result TEXT NOT NULL)"
        )
        row = cache.execute(
            "SELECT expires, result FROM covers WHERE cache_key = ?", (key,)
        ).fetchone()
        if row and row[0] > now:
            return json.loads(row[1])

        artwork = None
        if is_movie:
            artwork = find_movie_artwork(title)
        elif app_id == "com.tcl.tv" and title != channel_name:
            artwork = find_ard_artwork(title)
        if artwork is None and not is_movie:
            payload, _ = fetch(
                "https://api.tvmaze.com/search/shows?"
                + urllib.parse.urlencode({"q": title}),
                2_000_000,
            )
            show = select_show(json.loads(payload), title, app_id)
            if show and show.get("image"):
                image_url = show["image"].get("original") or show["image"].get("medium")
                if urllib.parse.urlparse(image_url).hostname != "static.tvmaze.com":
                    raise ValueError("Unerwarteter TVmaze-Bildhost")
                artwork = {"image_url": image_url, "source": show["url"]}
        if artwork is None and app_id == "com.tcl.tv":
            filename = CHANNEL_LOGOS.get(normalize(channel_name or ""))
            if filename:
                artwork = {
                    "image_url": "https://raw.githubusercontent.com/tv-logo/tv-logos/"
                    "main/countries/germany/" + filename,
                    "source": "https://github.com/tv-logo/tv-logos",
                }
        result = {"status": "no_unambiguous_cover", "image_url": None, "source": None}
        if artwork:
            image, content_type = fetch(artwork["image_url"], 5_000_000)
            extension = {
                "image/jpeg": "jpg",
                "image/png": "png",
                "image/webp": "webp",
            }.get(content_type)
            if extension is None:
                raise ValueError(f"Unerwarteter Bildtyp: {content_type}")
            images = directory.parent / "www" / "android_tv_media"
            images.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(image).hexdigest()[:16]
            filename = f"{key}_{digest}.{extension}"
            with tempfile.NamedTemporaryFile(dir=images, delete=False) as temporary:
                temporary.write(image)
                temporary_path = Path(temporary.name)
            temporary_path.replace(images / filename)
            result = {
                "status": "matched",
                "image_url": f"/local/android_tv_media/{filename}",
                "source": artwork["source"],
            }
        cache.execute(
            "INSERT OR REPLACE INTO covers VALUES (?, ?, ?)",
            (key, now + 86400, json.dumps(result)),
        )
        return result


def main():
    try:
        request = json.loads(base64.b64decode(sys.argv[1], validate=True))
        title = request["title"]
        app_id = request["app_id"]
        channel_name = request.get("channel_name")
        is_movie = request.get("is_movie", False)
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("Ungueltiger Titel fuer Cover-Suche")
        if not isinstance(app_id, str):
            raise ValueError("Ungueltige App-ID fuer Cover-Suche")
        if channel_name is not None and not isinstance(channel_name, str):
            raise ValueError("Ungueltiger Sendername fuer Cover-Suche")
        if not isinstance(is_movie, bool):
            raise ValueError("Ungueltiger Filmtyp fuer Cover-Suche")
        print(
            json.dumps(
                find_cover(title, app_id, channel_name=channel_name, is_movie=is_movie)
            )
        )
    except (
        OSError,
        ValueError,
        KeyError,
        sqlite3.Error,
        urllib.error.URLError,
    ) as error:
        logging.error("TV-Cover-Suche fehlgeschlagen: %s", error)
        print(json.dumps({"status": "error", "image_url": None, "error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
