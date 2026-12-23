import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.keyword import ROLE_PRIMARY, ROLE_SECONDARY, Keyword, TopicKeyword
from app.models.topic import Topic
from app.models.website import Website
from app.schemas.keyword import (
    KeywordFetchMetricsRequest,
    KeywordFetchMetricsResponse,
    KeywordIdsRequest,
    KeywordLibraryResponse,
    KeywordOut,
    KeywordUploadRequest,
    KeywordUploadResponse,
    TopicKeywordsRequest,
    TopicKeywordsResponse,
)
from app.services import keyword_library
from app.services.dataforseo import DataForSEOClient
from app.services.topic_rescoring import rescore_topic

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/websites",
    tags=["Keywords"],
)


def _get_website(db: Session, website_id: int) -> Website:
    website = db.get(Website, website_id)
    if website is None:
        raise HTTPException(status_code=404, detail="Website not found")
    return website


def _keyword_out(row: Keyword, used_in: int = 0) -> KeywordOut:
    return KeywordOut(
        id=row.id,
        keyword=row.keyword,
        source=row.source,
        search_volume=row.search_volume,
        cpc=row.cpc,
        competition=row.competition,
        has_metrics=row.metrics_fetched_at is not None,
        used_in=used_in,
        created_at=row.created_at,
    )


@router.get(
    "/{website_id}/keyword-library",
    response_model=KeywordLibraryResponse,
)
def list_keywords(
    website_id: int,
    db: Session = Depends(get_db),
):
    _get_website(db, website_id)

    # Pull in keywords the AI already suggested for this site's topics, so the
    # library shows every keyword in one place with its source.
    keyword_library.sync_ai_keywords(db, website_id)

    rows = db.scalars(
        select(Keyword)
        .where(Keyword.website_id == website_id)
        .order_by(Keyword.id.desc())
    ).all()

    # A keyword is "used" by a topic when the topic lists it among its AI
    # keyword ideas or the SEO team assigned it. Count each topic once.
    id_by_normalized = {r.normalized: r.id for r in rows}
    topics_by_keyword: dict[int, set[int]] = {}

    for topic in db.scalars(select(Topic).where(Topic.website_id == website_id)).all():
        for idea in topic.keyword_ideas or []:
            keyword_id = id_by_normalized.get(keyword_library.normalize(idea)) if isinstance(idea, str) else None
            if keyword_id is not None:
                topics_by_keyword.setdefault(keyword_id, set()).add(topic.id)

    for keyword_id, topic_id in db.execute(
        select(TopicKeyword.keyword_id, TopicKeyword.topic_id)
        .join(Keyword, Keyword.id == TopicKeyword.keyword_id)
        .where(Keyword.website_id == website_id)
    ).all():
        topics_by_keyword.setdefault(keyword_id, set()).add(topic_id)

    usage = {keyword_id: len(topic_ids) for keyword_id, topic_ids in topics_by_keyword.items()}

    return KeywordLibraryResponse(
        website_id=website_id,
        keywords=[_keyword_out(r, usage.get(r.id, 0)) for r in rows],
    )


@router.post(
    "/{website_id}/keyword-library/upload",
    response_model=KeywordUploadResponse,
)
def upload_keywords(
    website_id: int,
    payload: KeywordUploadRequest,
    db: Session = Depends(get_db),
):
    _get_website(db, website_id)

    keywords, skipped = keyword_library.parse_keyword_text(payload.text)
    if not keywords:
        raise HTTPException(
            status_code=422,
            detail="No keywords found. Use one keyword per line, or a CSV with keywords in the first column.",
        )
    if len(keywords) > keyword_library.MAX_UPLOAD_KEYWORDS:
        raise HTTPException(
            status_code=422,
            detail=f"Too many keywords. Upload at most {keyword_library.MAX_UPLOAD_KEYWORDS} at a time.",
        )

    result = keyword_library.add_uploaded_keywords(db, website_id, keywords)
    return KeywordUploadResponse(skipped=skipped, **result)


@router.post(
    "/{website_id}/keyword-library/delete",
)
def delete_keywords(
    website_id: int,
    payload: KeywordIdsRequest,
    db: Session = Depends(get_db),
):
    _get_website(db, website_id)

    # Topic assignments are removed with the keyword (ON DELETE CASCADE, and the
    # explicit delete below for databases that do not enforce foreign keys).
    owned = db.scalars(
        select(Keyword.id).where(
            Keyword.website_id == website_id,
            Keyword.id.in_(payload.ids),
        )
    ).all()
    if owned:
        affected_topic_ids = db.scalars(
            select(TopicKeyword.topic_id).where(TopicKeyword.keyword_id.in_(owned))
        ).all()
        db.execute(delete(TopicKeyword).where(TopicKeyword.keyword_id.in_(owned)))
        db.execute(delete(Keyword).where(Keyword.id.in_(owned)))
        db.flush()
        for topic in db.scalars(select(Topic).where(Topic.id.in_(affected_topic_ids))).all():
            db.refresh(topic)
            rescore_topic(db, topic)
        db.commit()

    return {"deleted": len(owned)}


@router.post(
    "/{website_id}/keyword-library/fetch-metrics",
    response_model=KeywordFetchMetricsResponse,
)
def fetch_keyword_metrics(
    website_id: int,
    payload: KeywordFetchMetricsRequest,
    db: Session = Depends(get_db),
):
    _get_website(db, website_id)

    query = select(Keyword).where(
        Keyword.website_id == website_id,
        # Only keywords never looked up, so nothing is paid for twice.
        Keyword.metrics_fetched_at.is_(None),
    )
    if payload.ids is not None:
        query = query.where(Keyword.id.in_(payload.ids))

    pending = db.scalars(query.order_by(Keyword.id)).all()
    batch = pending[: keyword_library.MAX_METRICS_BATCH]
    remaining = len(pending) - len(batch)

    if not batch:
        return KeywordFetchMetricsResponse(requested=0, with_data=0, remaining=0)

    try:
        results = DataForSEOClient().search_keywords([row.keyword for row in batch])
    except Exception as exc:
        logger.exception("DataForSEO keyword lookup failed for website %s", website_id)
        raise HTTPException(
            status_code=502,
            detail=f"Keyword metrics lookup failed: {exc}",
        ) from exc

    with_data = keyword_library.apply_metrics(batch, results)
    db.flush()

    # A primary keyword that just got numbers can now support its topic's score.
    primary_topic_ids = db.scalars(
        select(TopicKeyword.topic_id).where(
            TopicKeyword.role == ROLE_PRIMARY,
            TopicKeyword.keyword_id.in_([row.id for row in batch]),
        )
    ).all()
    for topic in db.scalars(select(Topic).where(Topic.id.in_(primary_topic_ids))).all():
        rescore_topic(db, topic)
    db.commit()

    return KeywordFetchMetricsResponse(
        requested=len(batch),
        with_data=with_data,
        remaining=remaining,
    )


def _topic_keywords(db: Session, topic: Topic) -> TopicKeywordsResponse:
    links = db.scalars(
        select(TopicKeyword).where(TopicKeyword.topic_id == topic.id).order_by(TopicKeyword.id)
    ).all()

    primary = None
    secondary: list[KeywordOut] = []
    for link in links:
        out = _keyword_out(link.keyword)
        if link.role == ROLE_PRIMARY:
            primary = out
        else:
            secondary.append(out)

    return TopicKeywordsResponse(topic_id=topic.id, primary=primary, secondary=secondary)


@router.get(
    "/topics/{topic_id}/keywords",
    response_model=TopicKeywordsResponse,
)
def get_topic_keywords(
    topic_id: int,
    db: Session = Depends(get_db),
):
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")
    return _topic_keywords(db, topic)


@router.put(
    "/topics/{topic_id}/keywords",
    response_model=TopicKeywordsResponse,
)
def set_topic_keywords(
    topic_id: int,
    payload: TopicKeywordsRequest,
    db: Session = Depends(get_db),
):
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    secondary_ids = list(dict.fromkeys(payload.secondary_ids))
    if payload.primary_id is not None and payload.primary_id in secondary_ids:
        raise HTTPException(
            status_code=422,
            detail="A keyword can't be both primary and secondary.",
        )

    wanted = ([payload.primary_id] if payload.primary_id is not None else []) + secondary_ids
    if wanted:
        valid = set(
            db.scalars(
                select(Keyword.id).where(
                    Keyword.website_id == topic.website_id,
                    Keyword.id.in_(wanted),
                )
            ).all()
        )
        if valid != set(wanted):
            raise HTTPException(
                status_code=422,
                detail="One or more keywords are not in this website's library.",
            )

    db.execute(delete(TopicKeyword).where(TopicKeyword.topic_id == topic_id))
    if payload.primary_id is not None:
        db.add(TopicKeyword(topic_id=topic_id, keyword_id=payload.primary_id, role=ROLE_PRIMARY))
    for keyword_id in secondary_ids:
        db.add(TopicKeyword(topic_id=topic_id, keyword_id=keyword_id, role=ROLE_SECONDARY))
    db.flush()
    db.refresh(topic)
    rescore_topic(db, topic)
    db.commit()

    return _topic_keywords(db, topic)
