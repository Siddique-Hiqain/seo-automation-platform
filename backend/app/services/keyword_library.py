"""Keyword library helpers: parsing uploads, de-duplicating, syncing AI keywords."""

import csv
import io
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.keyword import ROLE_PRIMARY, SOURCE_AI, SOURCE_UPLOADED, Keyword
from app.models.keyword_metric import KeywordMetric
from app.models.topic import Topic

MAX_KEYWORD_LENGTH = 255
MAX_UPLOAD_KEYWORDS = 5000
# DataForSEO accepts up to 1000 keywords per search-volume task.
MAX_METRICS_BATCH = 1000

_HEADER_NAMES = {"keyword", "keywords", "phrase", "search term", "query", "term"}


def focus_keyword_for_topic(topic) -> str:
    """The one keyword an article for this topic should be judged and published against.

    The primary keyword the SEO team assigned wins. Without one, fall back to
    the first AI keyword idea, which is what the platform always used before.
    Safe to call with None or an object that has no assignments.
    """
    if topic is None:
        return ""

    assignments = getattr(topic, "keyword_assignments", None)
    if isinstance(assignments, (list, tuple)):  # SQLAlchemy collections are lists
        for link in assignments:
            if getattr(link, "role", None) == ROLE_PRIMARY and getattr(link, "keyword", None) is not None:
                return link.keyword.keyword

    ideas = getattr(topic, "keyword_ideas", None)
    if isinstance(ideas, (list, tuple)):
        for idea in ideas:
            if isinstance(idea, str) and idea.strip():
                return idea.strip()
    return ""


def normalize(keyword: str) -> str:
    return re.sub(r"\s+", " ", keyword).strip().lower()


def parse_keyword_text(text: str) -> tuple[list[str], int]:
    """Extracts keywords from pasted text or CSV contents.

    Accepts one keyword per line, a CSV (the first column is the keyword; a
    header row is ignored), or a single comma-separated line. Returns the
    cleaned keywords in order, and how many entries were skipped for being too
    long. Duplicates are left for the caller to resolve.
    """
    text = text.replace("﻿", "").strip()
    if not text:
        return [], 0

    if "\n" not in text and "," in text:
        cells = [c for c in text.split(",")]
    else:
        cells = []
        for row in csv.reader(io.StringIO(text)):
            if row:
                cells.append(row[0])

    keywords: list[str] = []
    skipped = 0
    for index, cell in enumerate(cells):
        value = re.sub(r"\s+", " ", cell).strip().strip("\"'")
        if not value:
            continue
        if index == 0 and value.lower() in _HEADER_NAMES:
            continue
        if len(value) > MAX_KEYWORD_LENGTH:
            skipped += 1
            continue
        keywords.append(value)
    return keywords, skipped


def add_uploaded_keywords(
    db: Session,
    website_id: int,
    keywords: list[str],
) -> dict[str, int]:
    """Adds keywords to the library as `uploaded`.

    A keyword that already exists is not duplicated. If the existing one came
    from the AI, it becomes `uploaded`, since the SEO team's choice wins.
    """
    existing = {
        k.normalized: k
        for k in db.scalars(select(Keyword).where(Keyword.website_id == website_id)).all()
    }

    added = 0
    duplicates = 0
    claimed = 0
    seen: set[str] = set()

    for raw in keywords:
        key = normalize(raw)
        if not key or key in seen:
            duplicates += 1
            continue
        seen.add(key)

        current = existing.get(key)
        if current is None:
            row = Keyword(website_id=website_id, keyword=raw, normalized=key, source=SOURCE_UPLOADED)
            db.add(row)
            existing[key] = row
            added += 1
        elif current.source != SOURCE_UPLOADED:
            current.source = SOURCE_UPLOADED
            claimed += 1
        else:
            duplicates += 1

    db.commit()
    return {"added": added, "duplicates": duplicates, "claimed": claimed}


def sync_ai_keywords(db: Session, website_id: int) -> None:
    """Mirrors each topic's AI-generated `keyword_ideas` into the library.

    Idempotent. Existing rows (including uploaded ones) are left alone, except
    that metrics already fetched by topic research are copied onto rows that
    have none, so the library shows numbers that were already paid for.
    """
    topics = db.scalars(select(Topic).where(Topic.website_id == website_id)).all()
    if not topics:
        return

    existing = {
        k.normalized: k
        for k in db.scalars(select(Keyword).where(Keyword.website_id == website_id)).all()
    }

    metrics_by_keyword: dict[str, KeywordMetric] = {}
    topic_ids = [t.id for t in topics]
    for metric in db.scalars(
        select(KeywordMetric).where(KeywordMetric.topic_id.in_(topic_ids)).order_by(KeywordMetric.id)
    ).all():
        # Later rows win, so the most recent lookup is kept.
        metrics_by_keyword[normalize(metric.keyword)] = metric

    changed = False
    for topic in topics:
        for idea in topic.keyword_ideas or []:
            if not isinstance(idea, str):
                continue
            value = re.sub(r"\s+", " ", idea).strip()
            key = normalize(value)
            if not key or len(value) > MAX_KEYWORD_LENGTH:
                continue

            row = existing.get(key)
            if row is None:
                row = Keyword(website_id=website_id, keyword=value, normalized=key, source=SOURCE_AI)
                db.add(row)
                existing[key] = row
                changed = True

            metric = metrics_by_keyword.get(key)
            if metric is not None and row.metrics_fetched_at is None:
                row.search_volume = metric.search_volume
                row.cpc = metric.cpc
                row.competition = metric.competition
                row.metrics_fetched_at = metric.created_at or datetime.now(timezone.utc).replace(tzinfo=None)
                changed = True

    if changed:
        db.commit()


def apply_metrics(rows: list[Keyword], results: list[dict]) -> int:
    """Writes DataForSEO search-volume results onto keyword rows.

    Every requested row is stamped as fetched, even when DataForSEO returned no
    numbers for it, so it isn't billed again. Returns how many got a volume.
    """
    by_key = {normalize(str(r.get("keyword", ""))): r for r in results if isinstance(r, dict)}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with_data = 0
    for row in rows:
        result = by_key.get(row.normalized)
        if result:
            row.search_volume = result.get("search_volume")
            row.cpc = result.get("cpc")
            row.competition = result.get("competition")
            if result.get("search_volume") is not None:
                with_data += 1
        row.metrics_fetched_at = now
    return with_data
