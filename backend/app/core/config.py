from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SEO Automation API"
    app_env: str = "development"
    app_debug: bool = True
    database_url: str
    qdrant_url: str = "http://localhost:6333"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    qdrant_collection: str = "website_chunks"
    openrouter_api_key: str
    llm_model: str = "dots-studio/dots-3-note-preview:free"
    DATAFORSEO_LOGIN: str
    DATAFORSEO_PASSWORD: str
    wordpress_credentials_key: str = ""
    wordpress_request_timeout_seconds: int = 30
    scheduler_enabled: bool = True
    scheduler_poll_seconds: int = 30
    # Absolute external URL of this dashboard, e.g. https://app.example.com. Used
    # to build the OAuth redirect URI and to send users back into the SPA. When
    # empty it is derived from the incoming request.
    app_base_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    # Must exactly match an Authorized redirect URI in Google Cloud. When empty it
    # is built from app_base_url (or the request) + the callback path.
    google_redirect_uri: str = ""
    # Pull this many days of Search Console history on each daily sync.
    google_metrics_lookback_days: int = 30
    # Stock imagery for article featured and in-article images.
    pixabay_api_key: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
