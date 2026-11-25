"""Application settings, read once from environment variables (and an optional .env file)."""

from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

# The whole system reasons in Chilean local time. Storage is always UTC (timestamptz);
# conversion happens only at the edges (schedules, user-facing text).
TIMEZONE = ZoneInfo("America/Santiago")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    database_url: str = "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista"
    test_database_url: str = (
        "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista_test"
    )
    app_env: str = "development"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
