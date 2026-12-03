"""Exact-ID catalog resolution, failure behavior, caching and stale-result tests."""

import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import test_mediasession as helpers
from test_mediasession import entry, response

from custom_components.androidtv_media_session.const import CONF_PRIME_LOOKUP
from custom_components.androidtv_media_session.coordinator import (
    MediaSessionCoordinator,
)
from custom_components.androidtv_media_session.prime import (
    PRIME_APP,
    PrimeLookup,
    PrimeMetadata,
    parse_page,
)

ID = "amzn1.dv.gti.00000000-0000-0000-0000-000000000001"
OTHER_ID = "amzn1.dv.gti.00000000-0000-0000-0000-000000000002"
SOURCE = "https://www.amazon.de/gp/video/detail/B000EXAMPLE"
HTML = (
    "<title>Amazon.de: Example &amp; Movie ansehen | Prime Video</title>"
    '<script type="application/ld+json">'
    '{"@type":"Movie","name":"Example & Movie","duration":"PT1H32M"}'
    "</script>"
)


class PrimeParserTests(unittest.TestCase):
    def test_exact_hydration_id_provides_runtime_and_cover(self):
        record = {
            "catalogId": ID,
            "title": "Exact Movie",
            "duration": 6814,
            "images": {"packshot": "https://m.media-amazon.com/images/example.jpg"},
        }
        unrelated = {
            **record,
            "catalogId": OTHER_ID,
            "title": "Wrong Movie",
            "duration": 1234,
        }
        page = (
            '<script id="dv-web-page-hydration-data" type="application/json">'
            + json.dumps({"detail": [unrelated, record, record]})
            + "</script>"
        )
        result = parse_page(page, ID, SOURCE)
        self.assertEqual(result.title, "Exact Movie")
        self.assertEqual(result.duration, 6814)
        self.assertEqual(result.image_url, record["images"]["packshot"])

    def test_conflicting_hydration_runtime_is_rejected(self):
        page = (
            '<script id="dv-web-page-hydration-data" type="application/json">'
            + json.dumps(
                [
                    {"catalogId": ID, "title": "Movie", "duration": 5400},
                    {"catalogId": ID, "title": "Movie", "duration": 5500},
                ]
            )
            + "</script>"
        )
        with self.assertRaises(ValueError):
            parse_page(page, ID, SOURCE)

    def test_svg_icon_titles_do_not_pollute_the_document_title(self):
        result = parse_page(
            HTML + "<svg><title>Search</title></svg><svg><title>Share</title></svg>",
            ID,
            SOURCE,
        )
        self.assertEqual(result.title, "Example & Movie")

    def test_exact_page_title_and_structured_runtime(self):
        result = parse_page(HTML, ID, SOURCE)
        self.assertEqual(result.title, "Example & Movie")
        self.assertEqual(result.duration, 5520)
        self.assertEqual(result.content_id, ID)

    def test_missing_runtime_is_not_invented_from_page_numbers(self):
        result = parse_page(
            "<title>Amazon.de: Example ansehen | Prime Video</title>"
            "<p>Watch for 120 minutes, reviews: 5000</p>",
            ID,
            SOURCE,
        )
        self.assertEqual(result.title, "Example")
        self.assertIsNone(result.duration)

    def test_recommendation_runtime_does_not_replace_main_movie(self):
        result = parse_page(
            HTML.replace('"Example & Movie"', '"Another Film"'), ID, SOURCE
        )
        self.assertIsNone(result.duration)

    def test_errors_and_redirects_are_not_movie_metadata(self):
        for html, content_id, source in (
            ("<title>Robot Check</title>", ID, SOURCE),
            ("<title>Website Temporarily Unavailable</title>", ID, SOURCE),
            (HTML, 'bad"; command', SOURCE),
            (HTML, ID, "https://example.invalid/gp/video/detail/B000EXAMPLE"),
            (HTML, ID, "https://www.amazon.de/ap/signin"),
        ):
            with self.subTest(source=source, html=html), self.assertRaises(ValueError):
                parse_page(html, content_id, source)

    def test_cache_survives_new_lookup_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            page = MagicMock()
            page.read.return_value = HTML.encode()
            page.url = SOURCE
            page.headers.get_content_charset.return_value = "utf-8"
            page.__enter__.return_value = page
            cache = Path(directory) / "prime.sqlite3"
            with patch(
                "custom_components.androidtv_media_session.prime.urlopen",
                return_value=page,
            ) as fetch:
                first = PrimeLookup(cache).find(ID)
                second = PrimeLookup(cache).find(ID)
            self.assertEqual(first, second)
            fetch.assert_called_once()

    def test_http_503_is_explicit_and_never_cached_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "prime.sqlite3"
            with patch(
                "custom_components.androidtv_media_session.prime.urlopen",
                side_effect=HTTPError(SOURCE, 503, "Unavailable", {}, io.BytesIO()),
            ) as fetch:
                for _ in range(2):
                    with self.assertRaises(HTTPError):
                        PrimeLookup(cache).find(ID)
            self.assertEqual(fetch.call_count, 2)


class PrimeCoordinatorTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.RuntimeTests.asyncSetUp
    asyncTearDown = helpers.RuntimeTests.asyncTearDown

    async def test_http_failure_preserves_position_and_backs_off(self):
        coordinator = MediaSessionCoordinator(
            self.hass, entry(**{CONF_PRIME_LOOKUP: True})
        )
        self.reply = response(
            {"state": "playing", "app_id": PRIME_APP, "content_id": ID, "position": 120}
        )
        with patch.object(
            PrimeLookup, "find", side_effect=OSError("HTTP 503")
        ) as lookup:
            with self.assertLogs(
                "custom_components.androidtv_media_session.coordinator",
                level="WARNING",
            ):
                await coordinator.async_refresh()
                await coordinator._prime_task
            await coordinator.async_refresh()
            self.assertEqual(lookup.call_count, 1)
        self.assertEqual(coordinator.data.position, 120)
        self.assertIsNone(coordinator.data.title)
        self.assertEqual(coordinator.prime_status, "error")

    async def test_prime_is_opt_in(self):
        self.reply = response(
            {"state": "playing", "app_id": PRIME_APP, "content_id": ID}
        )
        with patch.object(PrimeLookup, "find") as lookup:
            await self.coordinator.async_refresh()
            lookup.assert_not_called()
        self.assertIsNone(self.coordinator.data.title)

    async def test_success_enriches_title_and_timing_without_replacing_live_values(
        self,
    ):
        coordinator = MediaSessionCoordinator(
            self.hass, entry(**{CONF_PRIME_LOOKUP: True})
        )
        self.reply = response(
            {"state": "playing", "app_id": PRIME_APP, "content_id": ID, "position": 60}
        )
        with patch.object(
            PrimeLookup,
            "find",
            return_value=PrimeMetadata(
                ID,
                "Example Movie",
                SOURCE,
                5400,
                "https://m.media-amazon.com/images/example.jpg",
            ),
        ):
            await coordinator.async_refresh()
            await coordinator._prime_task
        self.assertEqual(coordinator.data.title, "Example Movie")
        self.assertEqual(coordinator.data.position, 60)
        self.assertEqual(coordinator.data.duration, 5400)
        self.assertEqual(coordinator.prime_source, SOURCE)
        self.assertEqual(
            coordinator.cover.url, "https://m.media-amazon.com/images/example.jpg"
        )
        self.reply = response(
            {
                "state": "playing",
                "app_id": PRIME_APP,
                "content_id": ID,
                "title": "Live Title",
                "duration": 5500,
                "position": 80,
            }
        )
        await coordinator.async_refresh()
        self.assertEqual(coordinator.data.title, "Live Title")
        self.assertEqual(coordinator.data.duration, 5500)

    async def test_title_change_drops_stale_catalog_results(self):
        coordinator = MediaSessionCoordinator(
            self.hass, entry(**{CONF_PRIME_LOOKUP: True})
        )
        self.reply = response(
            {"state": "playing", "app_id": PRIME_APP, "content_id": ID}
        )
        with patch.object(
            PrimeLookup, "find", return_value=PrimeMetadata(ID, "Old Movie", SOURCE)
        ):
            await coordinator.async_refresh()
            await coordinator._prime_task
        self.assertEqual(coordinator.data.title, "Old Movie")
        self.reply = response({"state": "playing", "app_id": "com.netflix.ninja"})
        await coordinator.async_refresh()
        self.assertIsNone(coordinator.data.title)
        self.assertIsNone(coordinator.prime_source)

    async def test_slow_catalog_request_never_blocks_playback_poll(self):
        coordinator = MediaSessionCoordinator(
            self.hass, entry(**{CONF_PRIME_LOOKUP: True})
        )
        self.reply = response(
            {"state": "playing", "app_id": PRIME_APP, "content_id": ID}
        )
        pending = asyncio.Event()

        async def hold(key):
            await pending.wait()

        with patch.object(coordinator, "_async_find_prime", side_effect=hold):
            await asyncio.wait_for(coordinator.async_refresh(), 1)
            self.assertEqual(coordinator.data.content_id, ID)
            self.reply = response(
                {"state": "playing", "app_id": PRIME_APP, "content_id": OTHER_ID}
            )
            await asyncio.wait_for(coordinator.async_refresh(), 1)
            self.assertIsNone(coordinator.data.title)
            pending.set()
            await coordinator._prime_task
