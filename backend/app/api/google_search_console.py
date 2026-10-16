import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.article import Article
from app.models.article_search_metric import ArticleSearchMetric
from app.models.google_search_console_integration import GoogleSearchConsoleIntegration
from app.models.website import Website
from app.schemas.google_search_console import (
    ArticleSearchMetricsResponse,
    GscConnectResponse,
    GscIntegrationResponse,
    GscPropertyOption,
    GscSelectPropertyRequest,
    SearchMetricPoint,
    SearchMetricTotals,
)
from app.services.credential_cipher import CredentialConfigurationError
from app.services.google_search_console import (
    GoogleSearchConsoleConfigError,
    GoogleSearchConsoleError,
    create_authorization_url,
    disconnect,
    exchange_code,
    peek_state_website_id,
    resolve_base_url,
    resolve_redirect_uri,
    select_property,
    sync_website_metrics,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/google-search-console", tags=["Google Search Console"])

_NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _integration_response(integration: GoogleSearchConsoleIntegration) -> GscIntegrationResponse:
    return GscIntegrationResponse(
        id=integration.id,
        website_id=integration.website_id,
        status=integration.status,
        property=integration.property,
        properties=[
            GscPropertyOption(property=p.get("property"), permission=p.get("permission"))
            for p in (integration.available_properties or [])
            if p.get("property")
        ],
        connected_at=integration.connected_at.isoformat() if integration.connected_at else None,
    )


def _settings_redirect(base: str, website_id: int | None, params: dict) -> RedirectResponse:
    path = f"/c/{website_id}/settings/integrations" if website_id else "/"
    target = f"{base}{path}?{urlencode(params)}" if base else f"{path}?{urlencode(params)}"
    return RedirectResponse(target, status_code=302, headers=_NO_STORE)


@router.post("/websites/{website_id}/connect", response_model=GscConnectResponse)
def begin_connect(website_id: int, request: Request, response: Response, db: Session = Depends(get_db)):
    if db.get(Website, website_id) is None:
        raise HTTPException(status_code=404, detail="Website not found.")
    try:
        redirect_uri = resolve_redirect_uri(str(request.base_url))
        authorization_url = create_authorization_url(db, website_id, redirect_uri)
    except GoogleSearchConsoleConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CredentialConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return GscConnectResponse(authorization_url=authorization_url)


@router.get("/callback", include_in_schema=False)
def oauth_callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    base = resolve_base_url(str(request.base_url))
    website_id = peek_state_website_id(db, state) if state else None

    if error:
        return _settings_redirect(base, website_id, {"gsc": "error", "reason": error})
    if not state or not code:
        return _settings_redirect(base, website_id, {"gsc": "error", "reason": "missing_code"})

    try:
        integration = exchange_code(db, state, code)
    except (GoogleSearchConsoleError, GoogleSearchConsoleConfigError, CredentialConfigurationError) as exc:
        logger.info("Google Search Console connect failed: %s", exc)
        return _settings_redirect(base, website_id, {"gsc": "error", "reason": str(exc)[:200]})

    outcome = "connected" if integration.status == "connected" else "select"
    return _settings_redirect(base, integration.website_id, {"gsc": outcome})


@router.get("/websites/{website_id}", response_model=GscIntegrationResponse)
def get_integration(website_id: int, response: Response, db: Session = Depends(get_db)):
    integration = db.scalar(
        select(GoogleSearchConsoleIntegration).where(
            GoogleSearchConsoleIntegration.website_id == website_id,
            GoogleSearchConsoleIntegration.status.in_(("connected", "pending")),
        )
    )
    if integration is None:
        raise HTTPException(status_code=404, detail="Google Search Console is not connected.")
    response.headers["Cache-Control"] = "no-store"
    return _integration_response(integration)


@router.post("/websites/{website_id}/property", response_model=GscIntegrationResponse)
def choose_property(
    website_id: int,
    payload: GscSelectPropertyRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    try:
        integration = select_property(db, website_id, payload.property)
    except GoogleSearchConsoleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return _integration_response(integration)


@router.delete("/websites/{website_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_integration(website_id: int, db: Session = Depends(get_db)):
    disconnect(db, website_id)


@router.post("/websites/{website_id}/sync")
def sync_now(website_id: int, db: Session = Depends(get_db)):
    integration = db.scalar(
        select(GoogleSearchConsoleIntegration).where(
            GoogleSearchConsoleIntegration.website_id == website_id,
            GoogleSearchConsoleIntegration.status == "connected",
        )
    )
    if integration is None:
        raise HTTPException(status_code=404, detail="Google Search Console is not connected.")
    try:
        updated = sync_website_metrics(db, integration)
    except (GoogleSearchConsoleError, CredentialConfigurationError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"website_id": website_id, "rows_updated": updated}


@router.get("/articles/{article_id}/metrics", response_model=ArticleSearchMetricsResponse)
def article_metrics(article_id: int, response: Response, db: Session = Depends(get_db)):
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    integration = db.scalar(
        select(GoogleSearchConsoleIntegration).where(
            GoogleSearchConsoleIntegration.website_id == article.website_id,
            GoogleSearchConsoleIntegration.status == "connected",
        )
    )
    rows = db.scalars(
        select(ArticleSearchMetric)
        .where(ArticleSearchMetric.article_id == article_id)
        .order_by(ArticleSearchMetric.date)
    ).all()

    clicks = sum(r.clicks for r in rows)
    impressions = sum(r.impressions for r in rows)
    ctr = (clicks / impressions) if impressions else 0.0
    # Average position weighted by impressions (how Search Console aggregates it).
    position = (
        sum(r.position * r.impressions for r in rows) / impressions if impressions else 0.0
    )

    response.headers["Cache-Control"] = "no-store"
    return ArticleSearchMetricsResponse(
        article_id=article_id,
        property=integration.property if integration else None,
        has_data=bool(rows),
        totals=SearchMetricTotals(
            clicks=clicks, impressions=impressions, ctr=ctr, position=position
        ),
        series=[
            SearchMetricPoint(
                date=r.date.isoformat(),
                clicks=r.clicks,
                impressions=r.impressions,
                ctr=r.ctr,
                position=r.position,
            )
            for r in rows
        ],
    )
