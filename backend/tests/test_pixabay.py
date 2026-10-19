import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.core.config import settings
from app.services import pixabay
from app.services.wordpress import _is_allowed_image_url


class PixabayQueryTests(unittest.TestCase):
    def test_build_query_prefers_focus_keyword(self):
        article = SimpleNamespace(
            title="The Ultimate Guide",
            topic=SimpleNamespace(keyword_ideas=["emergency plumber", "leak repair"]),
        )
        self.assertEqual(pixabay.build_query(article), "emergency plumber")

    def test_build_query_falls_back_to_title_and_strips_punctuation(self):
        article = SimpleNamespace(title="Roof Repair: Costs & Tips!", topic=None)
        self.assertEqual(pixabay.build_query(article), "Roof Repair Costs Tips")

    def test_build_query_caps_length_to_six_words(self):
        article = SimpleNamespace(title="one two three four five six seven eight", topic=None)
        self.assertEqual(pixabay.build_query(article), "one two three four five six")


class PixabaySearchTests(unittest.TestCase):
    def _run(self, handler):
        previous = settings.pixabay_api_key
        settings.pixabay_api_key = "test-key"
        transport = httpx.MockTransport(handler)
        real_client = httpx.Client

        def test_client(**kwargs):
            kwargs.pop("transport", None)
            return real_client(transport=transport, **kwargs)

        try:
            with patch("app.services.pixabay.httpx.Client", side_effect=test_client):
                return pixabay.search_image("plumber")
        finally:
            settings.pixabay_api_key = previous

    def test_returns_large_image_url(self):
        def handler(request):
            self.assertIn("key=test-key", str(request.url))
            return httpx.Response(200, json={"hits": [{"largeImageURL": "https://cdn.pixabay.com/a.jpg"}]})

        self.assertEqual(self._run(handler), "https://cdn.pixabay.com/a.jpg")

    def test_returns_none_when_no_hits(self):
        self.assertIsNone(self._run(lambda r: httpx.Response(200, json={"hits": []})))

    def test_raises_on_http_error(self):
        previous = settings.pixabay_api_key
        settings.pixabay_api_key = "test-key"
        transport = httpx.MockTransport(lambda r: httpx.Response(429, json={}))
        real_client = httpx.Client

        def test_client(**kwargs):
            kwargs.pop("transport", None)
            return real_client(transport=transport, **kwargs)

        try:
            with patch("app.services.pixabay.httpx.Client", side_effect=test_client):
                with self.assertRaises(pixabay.PixabayError):
                    pixabay.search_image("plumber")
        finally:
            settings.pixabay_api_key = previous

    def test_no_key_returns_none(self):
        previous = settings.pixabay_api_key
        settings.pixabay_api_key = ""
        try:
            self.assertIsNone(pixabay.search_image("plumber"))
        finally:
            settings.pixabay_api_key = previous


class FeaturedMediaSsrfGuardTests(unittest.TestCase):
    def test_allows_only_https_pixabay(self):
        self.assertTrue(_is_allowed_image_url("https://cdn.pixabay.com/photo/x.jpg"))
        self.assertTrue(_is_allowed_image_url("https://pixabay.com/photo/x.jpg"))

    def test_blocks_other_hosts_and_schemes(self):
        self.assertFalse(_is_allowed_image_url("http://cdn.pixabay.com/x.jpg"))  # not https
        self.assertFalse(_is_allowed_image_url("https://evil.com/x.jpg"))
        self.assertFalse(_is_allowed_image_url("https://pixabay.com.evil.com/x.jpg"))
        self.assertFalse(_is_allowed_image_url("http://169.254.169.254/latest/meta-data/"))


if __name__ == "__main__":
    unittest.main()
