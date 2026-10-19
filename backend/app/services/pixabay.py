"""Pick a relevant featured image for an article from Pixabay (free stock).

We store only the chosen image URL on the article — Pixabay's CDN hosts the file,
and on publish the image is copied into the WordPress media library (see
services/wordpress.py). Pixabay images are free for commercial use with no
attribution required, so no credit is stored.
"""

from __future__ import annotations

import logging
import random

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.article import Article

logger = logging.getLogger(__name__)

PIXABAY_ENDPOINT = "https://pixabay.com/api/"
_TIMEOUT = 15.0
# Pick from the top matches so a "replace" gives a different, still-relevant image.
_PICK_POOL = 5


class PixabayError(RuntimeError):
    pass


def is_configured() -> bool:
    return bool(settings.pixabay_api_key)


def build_query(article: Article) -> str:
    """A short, plain search phrase from the article's focus keyword or title."""
    keywords = getattr(getattr(article, "topic", None), "keyword_ideas", None) or []
    base = (keywords[0] if keywords else None) or article.title or ""
    words = "".join(c if (c.isalnum() or c.isspace()) else " " for c in base).split()
    query = " ".join(words[:6])[:100]
    return query or (article.title or "")[:100]


def search_image(query: str) -> str | None:
    if not settings.pixabay_api_key or not query:
        return None
    params = {
        "key": settings.pixabay_api_key,
        "q": query,
        "image_type": "photo",
        "orientation": "horizontal",
        "safesearch": "true",
        "per_page": "20",
    }
    try:
        with httpx.Client(timeout=_TIMEOUT, trust_env=False) as client:
            response = client.get(PIXABAY_ENDPOINT, params=params)
    except httpx.RequestError as exc:
        raise PixabayError("Could not reach Pixabay.") from exc
    if response.status_code != 200:
        raise PixabayError(f"Pixabay request failed ({response.status_code}).")
    try:
        hits = response.json().get("hits", []) or []
    except ValueError as exc:
        raise PixabayError("Pixabay returned an unexpected response.") from exc
    if not hits:
        return None
    chosen = random.choice(hits[:_PICK_POOL])
    return chosen.get("largeImageURL") or chosen.get("webformatURL")


def attach_featured_image(db: Session, article_id: int) -> str | None:
    """Fetch and store a featured image. Best-effort: never raises."""
    article = db.get(Article, article_id)
    if article is None:
        return None
    try:
        url = search_image(build_query(article))
    except PixabayError as exc:
        logger.warning("Pixabay image fetch failed for article %s: %s", article_id, exc)
        return None
    if url:
        article.featured_image_url = url
        db.commit()
    return url
