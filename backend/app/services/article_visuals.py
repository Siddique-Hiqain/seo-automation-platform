"""Render the agent-chosen visual blocks into self-contained article HTML.

The writer agent decides *where* and *what kind* of visual each section needs and
emits a typed spec plus a ``[[visual:ID]]`` placeholder in the content. Here we
turn each spec into HTML the article can carry on its own:

- ``table``  -> the agent's own HTML table (native, no external call)
- ``chart``  -> a QuickChart image URL built from the agent's data
- ``image``  -> a Pixabay stock photo URL

Charts and images are referenced by URL here (so the editor preview renders them
immediately); on publish, services/wordpress.py copies each into the WordPress
media library. Rendering is best-effort: a bad or unknown block is dropped, never
raised, so it can't break article generation.
"""

from __future__ import annotations

import html
import json
import logging
import re
from urllib.parse import urlencode

from app.services import pixabay

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"\[\[visual:([A-Za-z0-9_-]+)\]\]")
_MAX_BLOCKS = 5

QUICKCHART_ENDPOINT = "https://quickchart.io/chart"


def quickchart_url(chart: dict) -> str:
    config = {
        "type": str(chart.get("type") or "bar"),
        "data": {
            "labels": chart.get("labels") or [],
            "datasets": chart.get("datasets") or [],
        },
        "options": {
            "title": {"display": bool(chart.get("title")), "text": str(chart.get("title") or "")},
        },
    }
    query = urlencode({"c": json.dumps(config, separators=(",", ":")), "w": "600", "h": "400", "bkg": "white"})
    return f"{QUICKCHART_ENDPOINT}?{query}"


# Theme-neutral inline styles so visuals look clean in the editor and on any
# WordPress theme (wp_kses keeps these border/padding/width CSS properties).
_FIGURE_STYLE = "margin:1.5em 0;overflow-x:auto"
_TABLE_STYLE = "width:100%;border-collapse:collapse;font-size:0.95em"
_TH_STYLE = "padding:10px 14px;text-align:left;font-weight:600;border:1px solid #d1d5db"
_TD_STYLE = "padding:10px 14px;border:1px solid #d1d5db"
_IMG_STYLE = "max-width:100%;height:auto;border-radius:8px"

_TABLE_TAG = re.compile(r"<table\b[^>]*>", re.IGNORECASE)
_TH_TAG = re.compile(r"<th\b[^>]*>", re.IGNORECASE)
_TD_TAG = re.compile(r"<td\b[^>]*>", re.IGNORECASE)


def _figure(inner_html: str) -> str:
    return f'<figure class="seoa-visual" style="{_FIGURE_STYLE}">{inner_html}</figure>'


def _image_figure(src: str, alt: str) -> str:
    return _figure(
        f'<img src="{html.escape(src, quote=True)}" alt="{html.escape(alt, quote=True)}" '
        f'loading="lazy" style="{_IMG_STYLE}" />'
    )


def _style_table(table_html: str) -> str:
    """Apply tasteful inline borders/padding so the table reads cleanly anywhere."""
    table_html = _TABLE_TAG.sub(f'<table style="{_TABLE_STYLE}">', table_html, count=1)
    table_html = _TH_TAG.sub(f'<th style="{_TH_STYLE}">', table_html)
    table_html = _TD_TAG.sub(f'<td style="{_TD_STYLE}">', table_html)
    return table_html


def _render_table(block: dict) -> str:
    table_html = block.get("html") or ""
    if "<table" not in table_html.lower():
        return ""
    return _figure(_style_table(table_html))


def _render_chart(block: dict) -> str:
    chart = block.get("chart") or {}
    if not chart.get("datasets") or not chart.get("labels"):
        return ""
    return _image_figure(quickchart_url(chart), str(chart.get("title") or "Chart"))


def _render_image(block: dict) -> str:
    prompt = str(block.get("prompt") or "").strip()
    if not prompt:
        return ""
    alt = str(block.get("alt") or prompt)
    try:
        src = pixabay.search_image(prompt)
    except pixabay.PixabayError:
        src = None
    return _image_figure(src, alt) if src else ""


_RENDERERS = {
    "table": _render_table,
    "chart": _render_chart,
    "image": _render_image,
}


def render_visuals(content: str, visuals: list | None) -> str:
    """Replace ``[[visual:ID]]`` placeholders in content with rendered HTML."""
    if not content:
        return content
    specs: dict[str, dict] = {}
    for block in (visuals or [])[:_MAX_BLOCKS]:
        if isinstance(block, dict) and block.get("id") is not None:
            specs[str(block["id"])] = block

    def replace(match: re.Match) -> str:
        block = specs.get(match.group(1))
        if not block:
            return ""
        renderer = _RENDERERS.get(str(block.get("type", "")).lower())
        if renderer is None:
            return ""
        try:
            return renderer(block)
        except Exception:  # a single bad block must never break the article
            logger.exception("Failed to render visual block %s", match.group(1))
            return ""

    return _TOKEN.sub(replace, content)
