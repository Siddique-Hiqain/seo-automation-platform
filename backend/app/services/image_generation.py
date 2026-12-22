"""Generate an article's featured image with our self-hosted image model.

The image server speaks the OpenAI images API (POST {IMAGE_API_URL}/images/generations,
answer in ``b64_json``); gpu-server/image_server.py is a ready one. The file is
saved under MEDIA_DIR and the article stores its local URL (/api/media/...). On
publish, services/wordpress.py reads the file and uploads it to the WordPress
media library.
"""

from __future__ import annotations

import base64
import binascii
import logging
import uuid
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.article import Article
from app.services.keyword_library import focus_keyword_for_topic

logger = logging.getLogger(__name__)

MEDIA_URL_PREFIX = "/api/media/"
_FEATURED_FOLDER = "featured"

# Magic bytes -> (content type, extension)
_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
)

_PROMPT_TEMPLATE = (
    "Professional editorial photograph for a blog article about {subject}. "
    "Realistic, natural lighting, sharp focus, high detail, clean modern composition. "
    "No text, no words, no letters, no watermark, no logos."
)


class ImageGenerationError(RuntimeError):
    pass


def is_configured() -> bool:
    return bool(settings.image_api_url)


def media_root() -> Path:
    return Path(settings.media_dir).resolve()


def build_prompt(article: Article) -> str:
    """A photo prompt from the article's focus keyword, or its title."""
    subject = focus_keyword_for_topic(getattr(article, "topic", None)) or article.title or ""
    subject = " ".join(subject.split())[:200]
    return _PROMPT_TEMPLATE.format(subject=subject or "this topic")


def _detect_type(data: bytes) -> tuple[str, str] | None:
    for signature, content_type, extension in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            return content_type, extension
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def generate_image(prompt: str) -> bytes:
    """Asks the image server for one image and returns its bytes."""
    url = settings.image_api_url.rstrip("/") + "/images/generations"
    headers = {"Content-Type": "application/json"}
    if settings.image_api_key:
        headers["Authorization"] = f"Bearer {settings.image_api_key}"
    payload = {
        "prompt": prompt,
        "n": 1,
        "size": settings.image_size,
        "response_format": "b64_json",
    }
    if settings.image_model:
        payload["model"] = settings.image_model

    try:
        response = httpx.post(
            url,
            headers=headers,
            json=payload,
            timeout=float(settings.image_timeout_seconds),
            trust_env=False,
        )
    except httpx.HTTPError as exc:
        raise ImageGenerationError(f"Could not reach the image server: {exc}") from exc
    if response.status_code != 200:
        raise ImageGenerationError(
            f"Image server returned {response.status_code}: {response.text[:300]}"
        )
    try:
        encoded = response.json()["data"][0]["b64_json"]
        return base64.b64decode(encoded, validate=True)
    except (ValueError, KeyError, IndexError, TypeError, binascii.Error) as exc:
        raise ImageGenerationError("Image server returned an unexpected response.") from exc


def save_image(data: bytes) -> str:
    """Stores image bytes under MEDIA_DIR and returns the URL to serve them at."""
    detected = _detect_type(data)
    if detected is None:
        raise ImageGenerationError("Image server returned something that is not a PNG, JPEG or WebP image.")
    _, extension = detected
    folder = media_root() / _FEATURED_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{extension}"
    (folder / name).write_bytes(data)
    return f"{MEDIA_URL_PREFIX}{_FEATURED_FOLDER}/{name}"


def _local_path(url: str | None) -> Path | None:
    """The file behind one of our /api/media/ URLs, or None. Never leaves MEDIA_DIR."""
    if not url or not url.startswith(MEDIA_URL_PREFIX):
        return None
    root = media_root()
    path = (root / url[len(MEDIA_URL_PREFIX):]).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return path


def read_local_image(url: str | None) -> tuple[bytes, str, str] | None:
    """(bytes, content type, extension) of a generated image, for uploading."""
    path = _local_path(url)
    if path is None:
        return None
    data = path.read_bytes()
    detected = _detect_type(data)
    if detected is None:
        return None
    return data, detected[0], detected[1]


def delete_local_image(url: str | None) -> None:
    path = _local_path(url)
    if path is not None:
        try:
            path.unlink()
        except OSError:
            logger.warning("Could not delete generated image %s", path)


def replace_featured_image(db: Session, article: Article) -> str:
    """Generate a new featured image and delete the old generated file.

    Raises ImageGenerationError when the image server fails.
    """
    try:
        url = save_image(generate_image(build_prompt(article)))
    except OSError as exc:
        raise ImageGenerationError(f"Could not save the image: {exc}") from exc
    previous = article.featured_image_url
    article.featured_image_url = url
    db.commit()
    delete_local_image(previous)
    return url


def attach_featured_image(db: Session, article_id: int) -> str | None:
    """Best-effort version for automatic use after writing: never raises."""
    article = db.get(Article, article_id)
    if article is None or not is_configured():
        return None
    try:
        return replace_featured_image(db, article)
    except ImageGenerationError as exc:
        logger.warning("Featured image generation failed for article %s: %s", article_id, exc)
        return None
