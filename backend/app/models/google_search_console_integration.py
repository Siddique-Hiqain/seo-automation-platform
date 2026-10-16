from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GoogleSearchConsoleIntegration(Base):
    """A website's connection to a Google Search Console property.

    Tokens are stored encrypted with the same Fernet cipher as WordPress
    credentials. ``status`` is ``pending`` after the OAuth exchange (tokens
    stored, property not yet chosen) and ``connected`` once a property is set.
    """

    __tablename__ = "google_search_console_integrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    google_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    property: Mapped[str | None] = mapped_column(String(512), nullable=True)
    available_properties: Mapped[list | None] = mapped_column(JSON, nullable=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expiry: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    scope: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    connected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
