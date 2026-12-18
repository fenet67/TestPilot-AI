"""Application configuration.

Single source of truth for settings. Values come from environment variables,
optionally loaded from ``backend/.env`` during local development. Secrets are
never hard-coded here; only names and safe defaults live in this file.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings, validated at startup."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_NAME: str = "TestPilot AI"
    VERSION: str = "0.1.0"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    DEBUG: bool = True

    API_PREFIX: str = "/api/v1"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # SQLAlchemy URL. The driver is explicit (psycopg 3) because SQLAlchemy still
    # defaults to psycopg2, which this project does not install. The local default
    # matches the setup steps in the README; production sets it in the environment
    # and never receives a password in code.
    DATABASE_URL: str = "postgresql+psycopg://testpilot:testpilot@127.0.0.1:5432/testpilot"
    # Echo generated SQL to the console. Off by default; useful when debugging a query.
    DB_ECHO: bool = False

    # Day 20: the Celery broker. Redis carries job ids only; job state is stored in
    # PostgreSQL. The app starts without Redis running; queueing a job answers 503.
    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    # Day 8: the decision model. The key is optional so the app, its docs and the
    # whole test suite run without one; ``/decide`` answers 503 until it is set.
    # A SecretStr keeps the value out of reprs, logs and tracebacks.
    OPENAI_API_KEY: SecretStr | None = None
    OPENAI_MODEL: str = "gpt-5-mini"
    OPENAI_TIMEOUT_SECONDS: float = 30.0
    # A decision is a tool call with a short reason, not an essay. Capping output
    # bounds both latency and cost per step.
    OPENAI_MAX_OUTPUT_TOKENS: int = 700
    # A test plan is several cases of prose, so it gets a larger cap than a decision.
    OPENAI_PLAN_MAX_OUTPUT_TOKENS: int = 1500
    # Day 18: knowledge notes are embedded with their own model so that retrieval is
    # cheap. Changing it means re-ingesting the corpus: vectors from two models are
    # not comparable.
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"

    @property
    def cors_origins(self) -> list[str]:
        """CORS_ORIGINS as a clean list, skipping empty entries."""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Cached accessor so settings are parsed once per process."""
    return Settings()


settings = get_settings()
