"""App-wide settings, read from environment variables / .env."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Threadline-AI"
    app_env: str = "development"
    api_version: str = "v1"
    debug: bool = False

    mongodb_database: str = "threadline_dev"

    google_api_key: str | None = None

    # Closet ingestion
    max_image_bytes: int = 10 * 1024 * 1024        # 10 MB
    draft_ttl_seconds: int = 24 * 60 * 60          # unconfirmed AI suggestions expire after 1 day
    min_attribute_confidence: float = 0.5          # below this, the AI suggestion is left blank

    @property
    def api_prefix(self) -> str:
        return f"/api/{self.api_version}"


settings = Settings()
