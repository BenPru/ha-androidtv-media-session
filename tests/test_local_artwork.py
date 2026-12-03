import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "local_package/android_tv_media")
)
import cover


def teaser(
    title, image="https://api.ardmediathek.de/image-service/images/example?w={width}"
):
    return {"longTitle": title, "images": {"aspect16x9": {"src": image}}}


class SatelliteArtworkTest(unittest.TestCase):
    def test_exact_film_artwork_uses_validated_image_and_removes_tracking_query(self):
        image = cover.select_movie_artwork(
            {
                "title": "Example Movie (film)",
                "type": "standard",
                "description": "2018 superhero film",
                "originalimage": {
                    "source": "https://upload.wikimedia.org/wikipedia/en/example.jpg?tracking=1"
                },
                "content_urls": {
                    "desktop": {"page": "https://en.wikipedia.org/wiki/Example_Movie"}
                },
            },
            "Example Movie",
        )
        self.assertEqual(
            image["image_url"], "https://upload.wikimedia.org/wikipedia/en/example.jpg"
        )

    def test_non_film_or_different_title_does_not_supply_movie_artwork(self):
        for values in (
            {
                "title": "Different Movie",
                "description": "2018 film",
                "type": "standard",
            },
            {
                "title": "Example",
                "description": "comic book character",
                "type": "standard",
            },
            {
                "title": "Example",
                "description": "film titles",
                "type": "disambiguation",
            },
        ):
            self.assertIsNone(cover.select_movie_artwork(values, "Example"))

    def test_movie_without_artwork_does_not_use_same_named_television_series(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "reader"
            directory.mkdir()
            with patch.object(cover, "find_movie_artwork", return_value=None):
                with patch.object(cover, "fetch") as television_lookup:
                    result = cover.find_cover(
                        "Example Movie",
                        "com.disney.disneyplus",
                        directory,
                        is_movie=True,
                    )
            self.assertEqual(result["status"], "no_unambiguous_cover")
            television_lookup.assert_not_called()

    def test_exact_reversed_programme_and_audio_version_share_artwork(self):
        image = cover.select_ard_artwork(
            [
                teaser("Das goldene Ei \u2013 Donna Leon"),
                teaser("Das goldene Ei \u2013 Donna Leon (Audiodeskription)"),
                teaser("Das goldene Amulett"),
            ],
            "Donna Leon - Das goldene Ei",
        )
        self.assertIn("w=960", image["image_url"])

    def test_partial_titles_and_ambiguous_images_are_not_used(self):
        self.assertIsNone(
            cover.select_ard_artwork([teaser("Das goldene Amulett")], "Das goldene Ei")
        )
        self.assertIsNone(
            cover.select_ard_artwork(
                [
                    teaser("Example programme"),
                    teaser(
                        "Example programme", "https://api.ardmediathek.de/image/other"
                    ),
                ],
                "Example programme",
            )
        )

    def test_unexpected_image_host_is_rejected(self):
        with self.assertRaises(ValueError):
            cover.select_ard_artwork(
                [teaser("Example programme", "https://unrelated.example/image.jpg")],
                "Example programme",
            )

    def test_missing_programme_art_uses_and_caches_matching_sender_logo(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "reader"
            directory.mkdir()

            def fetch(url, limit):
                if url.startswith("https://api.tvmaze.com/"):
                    return json.dumps([]).encode(), "application/json"
                self.assertTrue(url.endswith("/zdf-de.png"), url)
                return b"example-image", "image/png"

            with patch.object(cover, "find_ard_artwork", return_value=None):
                with patch.object(cover, "fetch", side_effect=fetch) as mocked:
                    first = cover.find_cover(
                        "Example programme",
                        "com.tcl.tv",
                        directory,
                        channel_name="ZDF HD",
                    )
                    second = cover.find_cover(
                        "Example programme",
                        "com.tcl.tv",
                        directory,
                        channel_name="ZDF HD",
                    )
            self.assertEqual(first["status"], "matched")
            self.assertEqual(first["source"], "https://github.com/tv-logo/tv-logos")
            self.assertEqual(second, first)
            self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
