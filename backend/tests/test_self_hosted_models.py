import base64
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.core.config import settings
from app.providers.llm import self_hosted
from app.providers.llm.self_hosted import SelfHostedLLMProvider, read_stream
from app.services import image_generation
from app.services.wordpress import _is_allowed_image_url

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _sse(*chunks):
    lines = [f"data: {json.dumps(c)}" for c in chunks]
    return lines + ["data: [DONE]"]


class _Settings:
    """Temporarily override settings attributes."""

    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.previous = {k: getattr(settings, k) for k in self.values}
        for k, v in self.values.items():
            setattr(settings, k, v)

    def __exit__(self, *exc):
        for k, v in self.previous.items():
            setattr(settings, k, v)


class ReadStreamTests(unittest.TestCase):
    def test_joins_content_and_reports_finish_reason(self):
        lines = _sse(
            {"choices": [{"delta": {"content": '{"a":'}}]},
            {"choices": [{"delta": {"content": " 1}"}, "finish_reason": "stop"}]},
        )
        self.assertEqual(read_stream(lines), ('{"a": 1}', "stop", False))

    def test_ignores_comments_blank_lines_and_reasoning(self):
        lines = [": keep-alive", ""] + _sse(
            {"choices": [{"delta": {"reasoning_content": "hmm"}}]},
            {"choices": [{"delta": {"content": "ok"}}]},
        )
        self.assertEqual(read_stream(lines), ("ok", None, True))

    def test_error_chunk_raises(self):
        with self.assertRaises(RuntimeError):
            read_stream(_sse({"error": {"message": "model not found"}}))


class SelfHostedProviderTests(unittest.TestCase):
    def _generate(self, handler):
        transport = httpx.MockTransport(handler)

        def fake_stream(method, url, **kwargs):
            kwargs.pop("trust_env", None)
            client = httpx.Client(transport=transport)
            return client.stream(method, url, **kwargs)

        with _Settings(llm_api_url="https://gpu.example/v1/", llm_api_key="k", llm_model="m"):
            with patch.object(self_hosted.httpx, "stream", side_effect=fake_stream):
                return SelfHostedLLMProvider().generate("sys", "user")

    def test_streams_from_chat_completions_and_strips_think_block(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers.get("Authorization")
            seen["body"] = json.loads(request.content)
            body = "\n".join(_sse({"choices": [{"delta": {"content": "<think>x</think>{\"ok\": true}"}}]}))
            return httpx.Response(200, text=body)

        self.assertEqual(self._generate(handler), '{"ok": true}')
        self.assertEqual(seen["url"], "https://gpu.example/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer k")
        self.assertTrue(seen["body"]["stream"])
        self.assertEqual(seen["body"]["model"], "m")

    def test_http_error_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "401"):
            self._generate(lambda request: httpx.Response(401, text="bad key"))

    def test_token_limit_is_explained(self):
        body = "\n".join(_sse({"choices": [{"delta": {}, "finish_reason": "length"}]}))
        with self.assertRaisesRegex(RuntimeError, "token limit"):
            self._generate(lambda request: httpx.Response(200, text=body))

    def test_missing_configuration_is_explained(self):
        with _Settings(llm_api_url="", llm_model=""):
            with self.assertRaisesRegex(RuntimeError, "LLM_API_URL"):
                SelfHostedLLMProvider().generate("s", "u")


class ImageGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.override = _Settings(
            media_dir=self.tmp.name, image_api_url="https://img.example/v1", image_api_key="k"
        )
        self.override.__enter__()

    def tearDown(self):
        self.override.__exit__()
        self.tmp.cleanup()

    def _post(self, response):
        return patch.object(image_generation.httpx, "post", return_value=response)

    def test_prompt_uses_title_when_topic_has_no_keyword(self):
        article = SimpleNamespace(title="Roof Repair Costs", topic=None)
        self.assertIn("Roof Repair Costs", image_generation.build_prompt(article))

    def test_generates_saves_and_reads_back(self):
        response = httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
        with self._post(response) as post:
            data = image_generation.generate_image("a house")
        self.assertEqual(post.call_args.args[0], "https://img.example/v1/images/generations")
        url = image_generation.save_image(data)
        self.assertTrue(url.startswith("/api/media/featured/") and url.endswith(".png"))
        self.assertEqual(image_generation.read_local_image(url), (PNG, "image/png", "png"))
        image_generation.delete_local_image(url)
        self.assertIsNone(image_generation.read_local_image(url))

    def test_server_error_raises(self):
        with self._post(httpx.Response(500, text="CUDA out of memory")):
            with self.assertRaisesRegex(image_generation.ImageGenerationError, "500"):
                image_generation.generate_image("x")

    def test_non_image_bytes_are_rejected(self):
        with self.assertRaises(image_generation.ImageGenerationError):
            image_generation.save_image(b"<html>not an image</html>")

    def test_local_paths_cannot_escape_media_dir(self):
        self.assertIsNone(image_generation.read_local_image("/api/media/../../etc/passwd"))
        self.assertIsNone(image_generation.read_local_image("https://example.com/x.png"))
        self.assertIsNone(image_generation.read_local_image(None))

    def test_attach_is_best_effort(self):
        article = SimpleNamespace(title="T", topic=None, featured_image_url=None)
        db = SimpleNamespace(get=lambda model, id: article, commit=lambda: None)
        with self._post(httpx.Response(503, text="loading")):
            self.assertIsNone(image_generation.attach_featured_image(db, 1))
        self.assertIsNone(article.featured_image_url)


class LegacyFeaturedImageAllowlistTests(unittest.TestCase):
    def test_old_pixabay_urls_still_publish_but_nothing_else_remote(self):
        self.assertTrue(_is_allowed_image_url("https://cdn.pixabay.com/photo/x.jpg"))
        self.assertFalse(_is_allowed_image_url("http://cdn.pixabay.com/x.jpg"))
        self.assertFalse(_is_allowed_image_url("https://pixabay.com.evil.com/x.jpg"))
        self.assertFalse(_is_allowed_image_url("http://169.254.169.254/latest/meta-data/"))


if __name__ == "__main__":
    unittest.main()
