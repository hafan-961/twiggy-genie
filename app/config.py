"""Settings, read from environment variables, .env.local or .env."""

import os

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Accept a plain Postgres URL (as Neon gives it) and select the psycopg 3 driver."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


class Settings(BaseSettings):
    # .env.local is where `neon init` writes the database URL; it wins over .env.
    # Real environment variables win over both.
    model_config = SettingsConfigDict(env_file=(".env", ".env.local"), extra="ignore")

    database_url: str = "postgresql+psycopg://twiggy@127.0.0.1:5433/twiggy"
    # Render sets RENDER_EXTERNAL_URL itself, so a deploy works without setting PUBLIC_URL.
    public_url: str = Field(
        default_factory=lambda: os.environ.get("RENDER_EXTERNAL_URL", "http://localhost:8010")
    )
    enforce_hours: bool = False
    token_ttl_days: int = 30
    order_step_seconds: int = Field(60, gt=0)
    # Genie, the chat agent. Without a key everything else still works.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"

    @field_validator("database_url")
    @classmethod
    def _driver(cls, value: str) -> str:
        return normalize_database_url(value)
