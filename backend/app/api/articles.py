from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.models.article import Article
from app.models.wordpress_integration import WordPressIntegration
from app.schemas.article import ArticleDetailResponse
from app.schemas.article import (
    ArticleScheduleRequest,
    ArticleUpdateRequest,
    ArticleWriteRequest,
)
from app.graphs.article_writer import ArticleWriterContext, article_writer_graph
from app.providers.llm.self_hosted import SelfHostedLLMProvider
from app.schemas.wordpress import WordPressPublishRequest, WordPressPublishResponse
from app.services.credential_cipher import (
    CredentialConfigurationError,
    CredentialDecryptionError,
)
from app.services import image_generation
from app.services.scheduler import (
    STATUS_FAILED,
    STATUS_SCHEDULED,
    isoformat_utc,
    to_naive_utc,
    utc_now,
)
from app.services.wordpress import (
    WordPressConfigurationError,
    WordPressPublishError,
    publish_article_to_wordpress,
)


router = APIRouter(
    prefix="/articles",
    tags=["Articles"]
)


def article_detail(article: Article) -> ArticleDetailResponse:
    return ArticleDetailResponse(
        id=article.id,
        website_id=article.website_id,
        topic_id=article.topic_id,
        title=article.title,
        meta_title=article.meta_title,
        meta_description=article.meta_description,
        content=article.content,
        faq=article.faq,
        status=article.status,
        wp_post_id=article.wp_post_id,
        wp_link=article.wp_link,
        featured_image_url=article.featured_image_url,
        scheduled_at=isoformat_utc(article.scheduled_at),
        created_at=str(article.created_at),
    )


@router.get(
    "/{article_id}",
    response_model=ArticleDetailResponse,
)
def get_article(
    article_id: int,
    db: Session = Depends(get_db),
):

    article = db.get(
        Article,
        article_id
    )

    if article is None:
        raise HTTPException(
            status_code=404,
            detail="Article not found"
        )

    return article_detail(article)

@router.post(
    "/{article_id}/rewrite",
    response_model=ArticleDetailResponse,
)
def rewrite_article(
    article_id: int,
    payload: ArticleWriteRequest | None = None,
    db: Session = Depends(get_db),
):
    """Writes the article again from its topic and overwrites the saved text.

    The title, meta tags, content and FAQs are replaced. Everything else stays:
    the WordPress post, status, schedule, slug and featured image.
    """
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    try:
        article_writer_graph.invoke(
            {
                "topic_id": article.topic_id,
                "topic": {},
                "keywords": [],
                "context": [],
                "word_count": payload.word_count if payload else None,
                "article": {},
                "article_id": article.id,
            },
            context=ArticleWriterContext(db=db, llm=SelfHostedLLMProvider()),
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Article rewriting failed: {exc}",
        ) from exc

    db.refresh(article)
    return article_detail(article)


@router.put(
    "/{article_id}",
)
def update_article(
    article_id: int,
    payload: ArticleUpdateRequest,
    db: Session = Depends(get_db),
):

    article = db.get(
        Article,
        article_id
    )

    if article is None:

        raise HTTPException(
            status_code=404,
            detail="Article not found"
        )

    if payload.title is not None:
        article.title = payload.title

    if payload.meta_title is not None:
        article.meta_title = payload.meta_title

    if payload.meta_description is not None:
        article.meta_description = payload.meta_description

    if payload.content is not None:
        article.content = payload.content

    if payload.faq is not None:
        article.faq = payload.faq


    db.commit()
    db.refresh(article)


    return {
        "message": "Article updated successfully",
        "article_id": article.id,
    }


@router.post(
    "/{article_id}/publish",
    response_model=WordPressPublishResponse,
)
def publish_article(
    article_id: int,
    payload: WordPressPublishRequest,
    db: Session = Depends(get_db),
):
    if db.get(Article, article_id) is None:
        raise HTTPException(status_code=404, detail="Article not found")

    try:
        return publish_article_to_wordpress(db, article_id, payload.status)
    except (CredentialConfigurationError, CredentialDecryptionError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except WordPressConfigurationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WordPressPublishError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/{article_id}/schedule",
    response_model=ArticleDetailResponse,
)
def schedule_article(
    article_id: int,
    payload: ArticleScheduleRequest,
    db: Session = Depends(get_db),
):
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    scheduled_at = to_naive_utc(payload.scheduled_at)
    if scheduled_at <= utc_now():
        raise HTTPException(
            status_code=422,
            detail="Choose a time in the future to schedule this article.",
        )

    integration = db.scalar(
        select(WordPressIntegration).where(
            WordPressIntegration.website_id == article.website_id,
            WordPressIntegration.status == "connected",
        )
    )
    if integration is None or not integration.application_password_encrypted:
        raise HTTPException(
            status_code=409,
            detail="Connect WordPress before scheduling this article to publish.",
        )

    article.scheduled_at = scheduled_at
    article.status = STATUS_SCHEDULED
    db.commit()
    db.refresh(article)
    return article_detail(article)


@router.delete(
    "/{article_id}/schedule",
    response_model=ArticleDetailResponse,
)
def unschedule_article(
    article_id: int,
    db: Session = Depends(get_db),
):
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    if article.status in {STATUS_SCHEDULED, STATUS_FAILED}:
        article.status = "draft"
    article.scheduled_at = None
    db.commit()
    db.refresh(article)
    return article_detail(article)


@router.post(
    "/{article_id}/featured-image",
    response_model=ArticleDetailResponse,
)
def refresh_featured_image(article_id: int, db: Session = Depends(get_db)):
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if not image_generation.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Image generation is not configured. Set IMAGE_API_URL.",
        )
    try:
        image_generation.replace_featured_image(db, article)
    except image_generation.ImageGenerationError as exc:
        raise HTTPException(status_code=502, detail=f"Image generation failed: {exc}") from exc
    db.refresh(article)
    return article_detail(article)


@router.delete(
    "/{article_id}/featured-image",
    response_model=ArticleDetailResponse,
)
def remove_featured_image(article_id: int, db: Session = Depends(get_db)):
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    previous = article.featured_image_url
    article.featured_image_url = None
    db.commit()
    image_generation.delete_local_image(previous)
    db.refresh(article)
    return article_detail(article)
