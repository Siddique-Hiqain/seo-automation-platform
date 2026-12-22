from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SEO Automation API"
    app_env: str = "development"
    app_debug: bool = True
    database_url: str
    qdrant_url: str = "http://localhost:6333"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    qdrant_collection: str = "website_chunks"
    # Self-hosted text LLM behind an OpenAI-compatible API (vLLM, SGLang, Ollama...).
    # Base URL including /v1, e.g. https://<pod-id>-8000.proxy.runpod.net/v1
    llm_api_url: str = ""
    llm_api_key: str = ""
    # Must match the model name the server reports (vLLM: --served-model-name).
    llm_model: str = ""
    # Prompt + this must fit in the server's --max-model-len (16384 in gpu-server/README.md).
    llm_max_tokens: int = 8000
    # Max seconds to wait for the next streamed chunk (not the whole answer).
    llm_read_timeout_seconds: int = 300
    # Self-hosted image model behind an OpenAI-compatible /images/generations
    # endpoint (see gpu-server/image_server.py). Empty disables featured images.
    image_api_url: str = ""
    image_api_key: str = ""
    image_model: str = ""
    image_size: str = "1344x768"
    image_timeout_seconds: int = 300
    # Where generated images are stored; served at /api/media/.
    media_dir: str = "media"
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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
