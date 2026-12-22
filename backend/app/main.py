from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from app.core.config import settings
from app.db.database import engine
from app.api.websites import router as websites_router
from app.api.articles import router as articles_router
from app.api.keywords import router as keywords_router
from app.api.wordpress import router as wordpress_router
from app.api.google_search_console import router as google_search_console_router
from app.services.scheduler import start_scheduler, stop_scheduler
from app.vector_store.qdrant import qdrant_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Publish scheduled articles from within the API process. Off during tests.
    if settings.scheduler_enabled and settings.app_env != "test":
        start_scheduler()
    try:
        yield
    finally:
        await stop_scheduler()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.app_debug,
    lifespan=lifespan,
)

# Routes defined in app/api all share the /api prefix.
api_router = APIRouter(prefix="/api")
api_router.include_router(websites_router)
api_router.include_router(articles_router)
api_router.include_router(keywords_router)
api_router.include_router(wordpress_router)
api_router.include_router(google_search_console_router)
app.include_router(api_router)

# Generated featured images. Served under /api so the Vite dev proxy and nginx
# already forward them to this app.
Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
app.mount("/api/media", StaticFiles(directory=settings.media_dir), name="media")


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "environment": settings.app_env,
    }

@app.get("/health/db")
def database_health_check():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

    return {
        "status": "ok",
        "database": "connected",
    }

@app.get("/health/qdrant")
def qdrant_health_check():
    qdrant_client.get_collections()

    return {
        "status": "ok",
        "qdrant": "connected",
    }
