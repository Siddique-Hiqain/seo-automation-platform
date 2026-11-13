from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

SOURCE_UPLOADED = "uploaded"
SOURCE_AI = "ai_suggested"

ROLE_PRIMARY = "primary"
ROLE_SECONDARY = "secondary"


class Keyword(Base):
    """A keyword in a website's library.

    `source` is where the keyword came from (the SEO team's upload or the AI's
    topic research). The metrics columns are separate on purpose: an uploaded
    keyword can still get DataForSEO numbers later. An empty
    `metrics_fetched_at` means the numbers were never fetched.
    """

    __tablename__ = "keywords"
    __table_args__ = (
        UniqueConstraint("website_id", "normalized", name="uq_keywords_website_normalized"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    keyword: Mapped[str] = mapped_column(String(255), nullable=False)
    # Lowercased, whitespace-collapsed form used to de-duplicate.
    normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default=SOURCE_UPLOADED)

    search_volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpc: Mapped[float | None] = mapped_column(Float, nullable=True)
    competition: Mapped[str | None] = mapped_column(String(100), nullable=True)
    metrics_fetched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    topic_links = relationship(
        "TopicKeyword",
        back_populates="keyword",
        cascade="all, delete-orphan",
    )


class TopicKeyword(Base):
    """Assigns a library keyword to one topic with a role (primary or secondary).

    The role lives here, not on the keyword, because the same keyword can be
    primary for one article and secondary for another.
    """

    __tablename__ = "topic_keywords"
    __table_args__ = (
        UniqueConstraint("topic_id", "keyword_id", name="uq_topic_keywords_topic_keyword"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    topic_id: Mapped[int] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    keyword_id: Mapped[int] = mapped_column(
        ForeignKey("keywords.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)

    keyword = relationship("Keyword", back_populates="topic_links")
