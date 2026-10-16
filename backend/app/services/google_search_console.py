"""Google Search Console OAuth + Search Analytics, over httpx (no Google SDK).

Security choices (see the review that motivated this):
- Authorization Code flow with **PKCE** (S256); a stolen ``code`` is useless
  without the verifier, which never leaves the server.
- ``state`` is an **opaque random nonce** stored in ``google_oauth_states`` — no
  internal ids are encoded in the URL. It is single-use and short-lived.
- Scope is **webmasters.readonly** (least privilege; we only read analytics).
- Tokens are stored encrypted with the same Fernet cipher as WordPress creds.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.article import Article
from app.models.article_search_metric import ArticleSearchMetric
from app.models.google_oauth_state import GoogleOAuthState
from app.models.google_search_console_integration import GoogleSearchConsoleIntegration
from app.services.credential_cipher import get_credential_cipher

logger = logging.getLogger(__name__)

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
SITES_ENDPOINT = "https://www.googleapis.com/webmasters/v3/sites"
SEARCH_ANALYTICS_URL = "https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
CALLBACK_PATH = "api/integrations/google-search-console/callback"
STATE_TTL = timedelta(minutes=10)
# Permission levels whose token can actually read Search Analytics.
USABLE_PERMISSIONS = {"siteOwner", "siteFullUser", "siteRestrictedUser"}
_HTTP_TIMEOUT = 30.0


class GoogleSearchConsoleError(RuntimeError):
    pass


class GoogleSearchConsoleConfigError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _require_oauth_config() -> None:
    if not settings.google_client_id or not settings.google_client_secret:
        raise GoogleSearchConsoleConfigError(
            "Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."
        )


def resolve_base_url(request_base_url: str | None) -> str:
    base = settings.app_base_url or (request_base_url or "")
    return base.rstrip("/")


def resolve_redirect_uri(request_base_url: str | None) -> str:
    if settings.google_redirect_uri:
        return settings.google_redirect_uri
    base = resolve_base_url(request_base_url)
    if not base:
        raise GoogleSearchConsoleConfigError(
            "Cannot determine the OAuth redirect URI. Set GOOGLE_REDIRECT_URI or APP_BASE_URL."
        )
    return f"{base}/{CALLBACK_PATH}"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:128]
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    return verifier, challenge


def create_authorization_url(db: Session, website_id: int, redirect_uri: str) -> str:
    _require_oauth_config()
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    now = utc_now()
    db.execute(delete(GoogleOAuthState).where(GoogleOAuthState.expires_at < now))
    db.add(
        GoogleOAuthState(
            state=state,
            website_id=website_id,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            expires_at=now + STATE_TTL,
        )
    )
    db.commit()
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_ENDPOINT}?{urlencode(params)}"


def peek_state_website_id(db: Session, state: str) -> int | None:
    """Read the website for a state without consuming it (to build a redirect)."""
    row = db.scalar(select(GoogleOAuthState.website_id).where(GoogleOAuthState.state == state))
    return row


def _consume_state(db: Session, state: str) -> GoogleOAuthState:
    row = db.scalar(
        select(GoogleOAuthState).where(GoogleOAuthState.state == state).with_for_update()
    )
    if row is None or row.consumed_at is not None or row.expires_at <= utc_now():
        raise GoogleSearchConsoleError("This Google sign-in link has expired. Start again from Connect.")
    row.consumed_at = utc_now()
    return row


def _token_request(data: dict) -> dict:
    _require_oauth_config()
    payload = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        **data,
    }
    try:
        with httpx.Client(timeout=_HTTP_TIMEOUT, trust_env=False) as client:
            response = client.post(TOKEN_ENDPOINT, data=payload)
    except httpx.RequestError as exc:
        raise GoogleSearchConsoleError("Could not reach Google to exchange the token.") from exc
    if response.status_code != 200:
        raise GoogleSearchConsoleError(f"Google rejected the token request ({response.status_code}).")
    return response.json()


def _fetch_sites(access_token: str) -> list[dict]:
    try:
        with httpx.Client(timeout=_HTTP_TIMEOUT, trust_env=False) as client:
            response = client.get(
                SITES_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"}
            )
    except httpx.RequestError as exc:
        raise GoogleSearchConsoleError("Could not list your Search Console properties.") from exc
    if response.status_code != 200:
        raise GoogleSearchConsoleError(f"Google could not list properties ({response.status_code}).")
    return response.json().get("siteEntry", []) or []


def exchange_code(db: Session, state: str, code: str) -> GoogleSearchConsoleIntegration:
    oauth_state = _consume_state(db, state)
    website_id = oauth_state.website_id
    tokens = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": oauth_state.redirect_uri,
            "code_verifier": oauth_state.code_verifier,
        }
    )
    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token")
    if not access_token or not refresh_token:
        # Without a refresh token we can't sync later; prompt=consent should prevent this.
        raise GoogleSearchConsoleError(
            "Google did not return a refresh token. Remove this app's access in your Google "
            "Account and connect again."
        )
    expires_in = int(tokens.get("expires_in", 3600))

    sites = _fetch_sites(access_token)
    properties = [
        {"property": entry.get("siteUrl"), "permission": entry.get("permissionLevel")}
        for entry in sites
        if entry.get("siteUrl")
    ]
    usable = [p for p in properties if p["permission"] in USABLE_PERMISSIONS]
    if not usable:
        raise GoogleSearchConsoleError(
            "This Google account has no Search Console property it can read. Verify a property "
            "in Search Console, then connect again."
        )

    cipher = get_credential_cipher()
    integration = db.scalar(
        select(GoogleSearchConsoleIntegration)
        .where(GoogleSearchConsoleIntegration.website_id == website_id)
        .with_for_update()
    )
    if integration is None:
        integration = GoogleSearchConsoleIntegration(website_id=website_id)
        db.add(integration)
    integration.access_token_encrypted = cipher.encrypt(access_token)
    integration.refresh_token_encrypted = cipher.encrypt(refresh_token)
    integration.token_expiry = utc_now() + timedelta(seconds=expires_in - 60)
    integration.scope = tokens.get("scope", SCOPE)
    integration.available_properties = usable
    # Auto-select when there is exactly one usable property.
    if len(usable) == 1:
        integration.property = usable[0]["property"]
        integration.status = "connected"
        integration.connected_at = utc_now()
    else:
        integration.property = None
        integration.status = "pending"
    integration.disconnected_at = None
    db.commit()
    db.refresh(integration)
    return integration


def _get_integration(db: Session, website_id: int) -> GoogleSearchConsoleIntegration | None:
    return db.scalar(
        select(GoogleSearchConsoleIntegration).where(
            GoogleSearchConsoleIntegration.website_id == website_id
        )
    )


def select_property(db: Session, website_id: int, property_id: str) -> GoogleSearchConsoleIntegration:
    integration = db.scalar(
        select(GoogleSearchConsoleIntegration)
        .where(GoogleSearchConsoleIntegration.website_id == website_id)
        .with_for_update()
    )
    if integration is None or not integration.refresh_token_encrypted:
        raise GoogleSearchConsoleError("Finish signing in with Google before choosing a property.")
    available = {p.get("property") for p in (integration.available_properties or [])}
    if property_id not in available:
        raise GoogleSearchConsoleError("That property is not available on the connected Google account.")
    integration.property = property_id
    integration.status = "connected"
    integration.connected_at = utc_now()
    integration.disconnected_at = None
    db.commit()
    db.refresh(integration)
    return integration


def disconnect(db: Session, website_id: int) -> None:
    integration = db.scalar(
        select(GoogleSearchConsoleIntegration)
        .where(GoogleSearchConsoleIntegration.website_id == website_id)
        .with_for_update()
    )
    if integration is None:
        return
    token_cipher = integration.refresh_token_encrypted
    if token_cipher:
        try:
            refresh_token = get_credential_cipher().decrypt(token_cipher)
            with httpx.Client(timeout=_HTTP_TIMEOUT, trust_env=False) as client:
                client.post(REVOKE_ENDPOINT, data={"token": refresh_token})
        except Exception:  # best-effort revoke; disconnect must still succeed
            logger.info("Could not revoke Google token for website %s", website_id)
    integration.status = "disconnected"
    integration.access_token_encrypted = None
    integration.refresh_token_encrypted = None
    integration.token_expiry = None
    integration.available_properties = None
    integration.disconnected_at = utc_now()
    db.commit()


def _ensure_access_token(db: Session, integration: GoogleSearchConsoleIntegration) -> str:
    cipher = get_credential_cipher()
    if (
        integration.access_token_encrypted
        and integration.token_expiry
        and integration.token_expiry > utc_now()
    ):
        return cipher.decrypt(integration.access_token_encrypted)
    if not integration.refresh_token_encrypted:
        raise GoogleSearchConsoleError("Google Search Console is not connected.")
    refresh_token = cipher.decrypt(integration.refresh_token_encrypted)
    tokens = _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})
    access_token = tokens.get("access_token")
    if not access_token:
        raise GoogleSearchConsoleError("Google did not return a new access token.")
    integration.access_token_encrypted = cipher.encrypt(access_token)
    integration.token_expiry = utc_now() + timedelta(seconds=int(tokens.get("expires_in", 3600)) - 60)
    db.commit()
    return access_token


def query_page_metrics(
    access_token: str,
    property_id: str,
    page_url: str,
    start: date,
    end: date,
) -> list[dict]:
    """Daily clicks/impressions/ctr/position for one page URL."""
    url = SEARCH_ANALYTICS_URL.format(site=quote(property_id, safe=""))
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "dimensions": ["date"],
        "dimensionFilterGroups": [
            {"filters": [{"dimension": "page", "operator": "equals", "expression": page_url}]}
        ],
        "rowLimit": 1000,
    }
    try:
        with httpx.Client(timeout=_HTTP_TIMEOUT, trust_env=False) as client:
            response = client.post(
                url, headers={"Authorization": f"Bearer {access_token}"}, json=body
            )
    except httpx.RequestError as exc:
        raise GoogleSearchConsoleError("Could not reach the Search Console API.") from exc
    if response.status_code != 200:
        raise GoogleSearchConsoleError(
            f"Search Console query failed ({response.status_code})."
        )
    return response.json().get("rows", []) or []


def _upsert_metric(db: Session, article_id: int, day: date, row: dict) -> None:
    existing = db.scalar(
        select(ArticleSearchMetric).where(
            ArticleSearchMetric.article_id == article_id, ArticleSearchMetric.date == day
        )
    )
    if existing is None:
        existing = ArticleSearchMetric(article_id=article_id, date=day)
        db.add(existing)
    existing.clicks = int(row.get("clicks", 0))
    existing.impressions = int(row.get("impressions", 0))
    existing.ctr = float(row.get("ctr", 0.0))
    existing.position = float(row.get("position", 0.0))


def sync_website_metrics(db: Session, integration: GoogleSearchConsoleIntegration) -> int:
    """Pull recent Search Console data for every published article of a website."""
    if integration.status != "connected" or not integration.property:
        return 0
    access_token = _ensure_access_token(db, integration)
    end = utc_now().date() - timedelta(days=2)  # GSC data lags ~2 days
    start = end - timedelta(days=max(1, settings.google_metrics_lookback_days))

    articles = db.scalars(
        select(Article).where(
            Article.website_id == integration.website_id, Article.wp_link.is_not(None)
        )
    ).all()
    updated = 0
    for article in articles:
        if not article.wp_link:
            continue
        try:
            rows = query_page_metrics(access_token, integration.property, article.wp_link, start, end)
        except GoogleSearchConsoleError as exc:
            logger.warning("Metrics query failed for article %s: %s", article.id, exc)
            continue
        for row in rows:
            keys = row.get("keys") or []
            if not keys:
                continue
            try:
                day = date.fromisoformat(keys[0])
            except (ValueError, TypeError):
                continue
            _upsert_metric(db, article.id, day, row)
            updated += 1
        db.commit()
    return updated


def sync_all_connected(db: Session) -> int:
    integrations = db.scalars(
        select(GoogleSearchConsoleIntegration).where(
            GoogleSearchConsoleIntegration.status == "connected",
            GoogleSearchConsoleIntegration.property.is_not(None),
        )
    ).all()
    total = 0
    for integration in integrations:
        try:
            total += sync_website_metrics(db, integration)
        except GoogleSearchConsoleError as exc:
            logger.warning("Metrics sync failed for website %s: %s", integration.website_id, exc)
            db.rollback()
    return total
