"""Background poller that publishes articles at their scheduled time.

Production runs a single uvicorn process (see docker/supervisord.conf), so an
in-process asyncio poller is enough and needs no Celery/Redis worker. The loop
claims every article whose ``scheduled_at`` has arrived, flips it to
``publishing`` so a later tick can't pick it up twice, then publishes each to
WordPress in a worker thread (the WordPress client and ORM calls are blocking).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone

from sqlalchemy import select, update

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.article import Article
from app.services.credential_cipher import (
    CredentialConfigurationError,
    CredentialDecryptionError,
)
from app.services.wordpress import (
    WordPressConfigurationError,
    WordPressConnectionError,
    WordPressPublishError,
    publish_article_to_wordpress,
)

logger = logging.getLogger(__name__)

# Article.status values used by the schedule flow.
STATUS_SCHEDULED = "scheduled"
STATUS_PUBLISHING = "publishing"
STATUS_FAILED = "schedule_failed"

_PUBLISH_ERRORS = (
    WordPressConfigurationError,
    WordPressConnectionError,
    WordPressPublishError,
    CredentialConfigurationError,
    CredentialDecryptionError,
)


def utc_now() -> datetime:
    """Current time as a naive UTC datetime, matching how times are stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_naive_utc(value: datetime) -> datetime:
    """Normalize any datetime to naive UTC. A naive value is assumed to be UTC."""
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def isoformat_utc(value: datetime | None) -> str | None:
    """Serialize a stored (naive UTC) datetime as an explicit-UTC ISO string."""
    if value is None:
        return None
    return value.replace(microsecond=0).isoformat() + "Z"


def _claim_due_article_ids(now: datetime) -> list[int]:
    """Flip every due scheduled article to ``publishing`` and return their ids."""
    db = SessionLocal()
    try:
        due = list(
            db.scalars(
                select(Article.id).where(
                    Article.status == STATUS_SCHEDULED,
                    Article.scheduled_at.is_not(None),
                    Article.scheduled_at <= now,
                )
            ).all()
        )
        if not due:
            return []
        db.execute(
            update(Article)
            .where(Article.id.in_(due))
            .values(status=STATUS_PUBLISHING)
        )
        db.commit()
        return due
    finally:
        db.close()


def _mark_failed(db, article_id: int) -> None:
    db.rollback()
    failed = db.get(Article, article_id)
    if failed is not None and failed.status == STATUS_PUBLISHING:
        failed.status = STATUS_FAILED
        db.commit()


def _publish_due_article(article_id: int) -> None:
    """Publish one claimed article; mark it failed if WordPress rejects it."""
    db = SessionLocal()
    try:
        article = db.get(Article, article_id)
        if article is None or article.status != STATUS_PUBLISHING:
            return
        try:
            publish_article_to_wordpress(db, article_id, "publish")
            logger.info("Scheduled article %s published to WordPress", article_id)
        except _PUBLISH_ERRORS as exc:
            _mark_failed(db, article_id)
            logger.warning("Scheduled publish failed for article %s: %s", article_id, exc)
        except Exception:
            # Never leave an article stuck in "publishing" on an unexpected error.
            _mark_failed(db, article_id)
            logger.exception("Unexpected error publishing scheduled article %s", article_id)
    finally:
        db.close()


def _recover_orphaned_claims() -> None:
    """Return any rows left as ``publishing`` by a crash to ``scheduled``.

    Safe because only this single process publishes, so nothing is genuinely
    mid-publish when the poller starts.
    """
    db = SessionLocal()
    try:
        result = db.execute(
            update(Article)
            .where(Article.status == STATUS_PUBLISHING)
            .values(status=STATUS_SCHEDULED)
        )
        db.commit()
        if result.rowcount:
            logger.info("Requeued %s article(s) left mid-publish", result.rowcount)
    finally:
        db.close()


_last_metrics_sync: date | None = None


def _run_metrics_sync() -> None:
    from app.services.google_search_console import sync_all_connected

    db = SessionLocal()
    try:
        updated = sync_all_connected(db)
        if updated:
            logger.info("Search Console sync updated %s metric row(s)", updated)
    finally:
        db.close()


async def _maybe_sync_metrics() -> None:
    """Pull Search Console data once per day (and once at startup)."""
    global _last_metrics_sync
    today = utc_now().date()
    if _last_metrics_sync == today:
        return
    _last_metrics_sync = today
    try:
        await asyncio.to_thread(_run_metrics_sync)
    except Exception:
        logger.exception("Search Console metrics sync failed")


async def _run_loop() -> None:
    interval = max(5, settings.scheduler_poll_seconds)
    logger.info("Scheduled-publish poller started (every %ss)", interval)
    try:
        await asyncio.to_thread(_recover_orphaned_claims)
    except Exception:
        logger.exception("Scheduled-publish recovery failed")
    while True:
        try:
            due = await asyncio.to_thread(_claim_due_article_ids, utc_now())
            for article_id in due:
                await asyncio.to_thread(_publish_due_article, article_id)
            await _maybe_sync_metrics()
        except asyncio.CancelledError:
            raise
        except Exception:  # keep the loop alive across transient DB/network errors
            logger.exception("Scheduled-publish poller iteration failed")
        await asyncio.sleep(interval)


_task: asyncio.Task | None = None


def start_scheduler() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_run_loop())


async def stop_scheduler() -> None:
    global _task
    if _task is None:
        return
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
