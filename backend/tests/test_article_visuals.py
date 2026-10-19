import unittest
from unittest.mock import patch

from app.services import article_visuals
from app.services.wordpress import _host_allowed, _CONTENT_IMAGE_HOSTS


class VisualUrlTests(unittest.TestCase):
    def test_quickchart_url_encodes_config(self):
        url = article_visuals.quickchart_url(
            {"type": "bar", "title": "Costs", "labels": ["A", "B"], "datasets": [{"label": "x", "data": [1, 2]}]}
        )
        self.assertTrue(url.startswith("https://quickchart.io/chart?"))
        self.assertIn("bar", url)

class RenderVisualsTests(unittest.TestCase):
    def test_table_block_is_inlined(self):
        content = "Intro\n[[visual:1]]\nOutro"
        out = article_visuals.render_visuals(
            content, [{"id": 1, "type": "table", "html": "<table><tr><td>x</td></tr></table>"}]
        )
        self.assertIn("<figure", out)
        self.assertIn("<table style=", out)  # inline styling applied
        self.assertIn("border:1px solid", out)
        self.assertNotIn("[[visual:1]]", out)

    def test_chart_block_becomes_quickchart_image(self):
        out = article_visuals.render_visuals(
            "[[visual:c]]",
            [{"id": "c", "type": "chart", "chart": {"type": "line", "labels": ["A"], "datasets": [{"data": [1]}]}}],
        )
        self.assertIn("quickchart.io/chart", out)
        self.assertIn("<img", out)

    def test_image_uses_pixabay(self):
        with patch("app.services.article_visuals.pixabay.search_image", return_value="https://cdn.pixabay.com/x.jpg"):
            out = article_visuals.render_visuals(
                "[[visual:1]]", [{"id": 1, "type": "image", "prompt": "dog", "alt": "dog"}]
            )
        self.assertIn("cdn.pixabay.com/x.jpg", out)

    def test_image_dropped_when_no_stock_found(self):
        with patch("app.services.article_visuals.pixabay.search_image", return_value=None):
            out = article_visuals.render_visuals(
                "a[[visual:1]]b", [{"id": 1, "type": "image", "prompt": "dog", "alt": "dog"}]
            )
        self.assertEqual(out, "ab")

    def test_unknown_and_malformed_blocks_are_dropped(self):
        out = article_visuals.render_visuals(
            "a[[visual:1]]b[[visual:missing]]c",
            [{"id": 1, "type": "table", "html": "no table here"}],  # invalid table
        )
        self.assertEqual(out, "abc")

    def test_caps_to_five_blocks(self):
        visuals = [{"id": i, "type": "image", "prompt": f"p{i}"} for i in range(7)]
        tokens = "".join(f"[[visual:{i}]]" for i in range(7))
        with patch("app.services.article_visuals.pixabay.search_image", return_value="https://cdn.pixabay.com/x.jpg"):
            out = article_visuals.render_visuals(tokens, visuals)
        self.assertEqual(out.count("<figure"), 5)


class ContentImageHostAllowlistTests(unittest.TestCase):
    def test_allows_content_generators_over_https(self):
        for url in (
            "https://quickchart.io/chart?c=%7B%7D",
            "https://cdn.pixabay.com/x.jpg",
        ):
            self.assertTrue(_host_allowed(url, _CONTENT_IMAGE_HOSTS), url)

    def test_blocks_other_hosts_and_http(self):
        self.assertFalse(_host_allowed("http://quickchart.io/chart", _CONTENT_IMAGE_HOSTS))
        self.assertFalse(_host_allowed("https://evil.com/x.jpg", _CONTENT_IMAGE_HOSTS))
        self.assertFalse(_host_allowed("https://quickchart.io.evil.com/x", _CONTENT_IMAGE_HOSTS))
        self.assertFalse(_host_allowed("https://image.pollinations.ai/prompt/cat", _CONTENT_IMAGE_HOSTS))


if __name__ == "__main__":
    unittest.main()
