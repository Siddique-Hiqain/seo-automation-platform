"""Recalculates one topic's priority score from the SEO team's primary keyword."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.graphs.topic_scoring import priority_level_for, score_from_metric
from app.models.article import Article
from app.models.keyword import ROLE_PRIMARY, TopicKeyword
from app.models.keyword_metric import KeywordMetric
from app.models.topic import Topic


def _primary_metric(db: Session, topic_id: int) -> tuple[str, dict] | None:
    """The primary keyword's metrics, or None when there is no usable number.

    A primary keyword that was never looked up, or came back with no search
    volume, can't support a score, so it is treated as "no metrics".
    """
    link = db.scalar(
        select(TopicKeyword).where(
            TopicKeyword.topic_id == topic_id,
            TopicKeyword.role == ROLE_PRIMARY,
        )
    )
    if link is None:
        return None

    keyword = link.keyword
    if keyword.metrics_fetched_at is None or keyword.search_volume is None:
        return None

    return keyword.keyword, {
        "search_volume": keyword.search_volume,
        "cpc": keyword.cpc,
        "competition": keyword.competition,
    }


def _ai_metric(db: Session, topic_id: int) -> dict | None:
    """The metrics of the AI keyword with the highest volume, as the full run uses."""
    metrics = db.scalars(select(KeywordMetric).where(KeywordMetric.topic_id == topic_id)).all()
    if not metrics:
        return None
    best = max(metrics, key=lambda m: m.search_volume or 0)
    return {
        "search_volume": best.search_volume,
        "cpc": best.cpc,
        "competition": best.competition,
    }


def rescore_topic(db: Session, topic: Topic) -> bool:
    """Updates the topic's priority score from its primary keyword. Returns True if it changed.

    - Topics that already have an article are left alone: they were written for
      the original reason, so their score shouldn't move afterwards.
    - With a primary keyword that has metrics, the score is based on it.
    - With no usable primary, a score that was based on a primary goes back to
      the AI-keyword score. A score that never changed is not touched.
    Does not commit; the caller does.
    """
    if db.scalar(select(Article.id).where(Article.topic_id == topic.id).limit(1)) is not None:
        return False

    primary = _primary_metric(db, topic.id)

    if primary is not None:
        keyword_text, metric = primary
        score = score_from_metric(metric, topic.business_value)
        if (
            topic.priority_score == score
            and topic.score_keyword == keyword_text
        ):
            return False
        topic.priority_score = score
        topic.priority_level = priority_level_for(score)
        topic.score_keyword = keyword_text
        return True

    if topic.score_keyword is None:
        return False

    # The primary was removed or has no metrics: go back to the AI-based score.
    topic.score_keyword = None
    ai = _ai_metric(db, topic.id)
    if ai is not None:
        score = score_from_metric(ai, topic.business_value)
        topic.priority_score = score
        topic.priority_level = priority_level_for(score)
    return True
