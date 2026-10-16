from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GoogleOAuthState(Base):
    """A single-use, server-side CSRF token for the Google OAuth round trip.

    The ``state`` sent to Google is an opaque random nonce — no internal ids are
    encoded in it. Everything the callback needs (which website, the PKCE
    verifier, the exact redirect URI) is looked up here by that nonce.
    """

    __tablename__ = "google_oauth_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    state: Mapped[str] = mapped_column(
        String(64).with_variant(String(64, collation="ascii_bin"), "mysql"), unique=True
    )
    website_id: Mapped[int] = mapped_column(Integer, nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
