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
    enforce_hours: bool = True  # false: orders at any hour, to develop or show it at night
    # The weather in our cities, from Open-Meteo.com, for what comes first. false: only the time of
    # day counts.
    weather: bool = True
    token_ttl_days: int = 30
    order_step_seconds: int = Field(60, gt=0)
    # Logging in with Google, Facebook or X. One without both its keys is off, and not shown.
    google_client_id: str = ""
    google_client_secret: SecretStr | None = None
    facebook_client_id: str = ""
    facebook_client_secret: SecretStr | None = None
    x_client_id: str = ""
    x_client_secret: SecretStr | None = None
    # Genie, the chat agent, needs at least one of these. Without any, everything else works.
    gemini_api_key: SecretStr | None = None
    gemini_api_key_2: SecretStr | None = None  # each second key is asked when the first can't
    groq_api_key: SecretStr | None = None
    groq_api_key_2: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    # A human voice for Genie: Sarvam's, and Deepgram's (English only) when Sarvam can't. Without
    # either, the browser's own voice reads.
    sarvam_api_key: SecretStr | None = None
    sarvam_api_key_2: SecretStr | None = None  # asked when the first one can't
    deepgram_api_key: SecretStr | None = None
    # Tried in this order: if one fails or is slow, the next answers. Entries without a key
    # are skipped. Gemini 3.1 does best in the evals. Groq's model is quicker and hardly ever
    # stuck, but its free plan allows only 100 requests a day, so it is the first backup. Free
    # limits are per model, so the later ones mostly help on a day when the first are used up.
    genie_models: str = (
        "gemini:gemini-3.1-flash-lite,"
        "groq:openai/gpt-oss-120b,"
        "gemini:gemini-3.5-flash-lite,"
        "gemini:gemini-3-flash-preview,"
        "groq:openai/gpt-oss-20b,"
        "gemini:gemini-4-helium,"
        "openrouter:nvidia/nemotron-3.5-super-vl:free,"
        "openrouter:openrouter/free"
    )

    def login_keys(self, provider: str) -> tuple[str, str] | None:
        """The client id and secret for "google", "facebook" or "x"."""
        client_id = getattr(self, f"{provider}_client_id")
        secret = getattr(self, f"{provider}_client_secret")
        return (client_id, secret.get_secret_value()) if client_id and secret else None

    @field_validator("database_url")
    @classmethod
    def _driver(cls, value: str) -> str:
        return normalize_database_url(value)
