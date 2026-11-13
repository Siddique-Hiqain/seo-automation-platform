from datetime import datetime

from pydantic import BaseModel, Field

MIN_WORD_COUNT = 300
MAX_WORD_COUNT = 4000


class ArticleWriteRequest(BaseModel):
    # Optional target length. None keeps the writer's default long-form length.
    word_count: int | None = Field(
        default=None,
        ge=MIN_WORD_COUNT,
        le=MAX_WORD_COUNT,
    )


class ArticleWriterResponse(BaseModel):
    topic_id: int
    article: dict

class ArticleItem(BaseModel):
    id: int | None = None
    topic_id: int
    title: str
    status: str | None = None
    scheduled_at: str | None = None
    created_at: str | None = None

class ArticleListResponse(BaseModel):
    written: list[ArticleItem]
    unwritten: list[ArticleItem]

class ArticleDetailResponse(BaseModel):
    id: int
    website_id: int
    topic_id: int
    title: str
    meta_title: str | None = None
    meta_description: str | None = None
    content: str
    faq: list | None = None
    status: str
    wp_post_id: int | None = None
    wp_link: str | None = None
    featured_image_url: str | None = None
    scheduled_at: str | None = None
    created_at: str | None = None

class ArticleScheduleRequest(BaseModel):
    # An ISO 8601 instant. Clients send UTC (e.g. "2026-10-20T14:30:00Z"); an
    # offset is accepted too. A naive value is treated as UTC.
    scheduled_at: datetime

class ArticleUpdateRequest(BaseModel):
    title: str | None = None
    meta_title: str | None = None
    meta_description: str | None = None
    content: str | None = None
    faq: list | None = None
