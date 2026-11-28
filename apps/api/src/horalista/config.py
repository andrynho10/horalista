"""Application settings, read once from environment variables (and an optional .env file)."""

from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The whole system reasons in Chilean local time. Storage is always UTC (timestamptz);
# conversion happens only at the edges (schedules, user-facing text).
TIMEZONE = ZoneInfo("America/Santiago")

NombreProveedor = Literal["fake", "anthropic", "openai", "ollama"]
Esfuerzo = Literal["low", "medium", "high", "xhigh", "max"]
# local = multilingual model on CPU; hash = word overlap only (tests); none = full-text search.
NombreEmbeddings = Literal["local", "hash", "none"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    database_url: str = "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista"
    test_database_url: str = (
        "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista_test"
    )
    # Evals run against their own database (created and migrated by the runner); every scenario
    # is rolled back, so it never fills up.
    evals_database_url: str = (
        "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista_evals"
    )
    app_env: str = "development"
    log_level: str = "INFO"

    # --- LLM ---
    llm_provider: NombreProveedor = "fake"
    # Empty = the provider's default (claude-opus-5-5 for anthropic). Required for openai/ollama.
    llm_model: str = ""
    llm_effort: Esfuerzo = "medium"  # Claude only
    # Read here (not only by the SDK) because pydantic-settings does not export .env values to
    # os.environ, so the SDKs would not see keys written in .env.
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    ollama_base_url: str = "http://localhost:11434/v1"

    # --- FAQ retrieval (RAG) ---
    embeddings_provider: NombreEmbeddings = "local"

    # --- Agent limits ---
    agente_max_pasos: int = 6
    agente_timeout_s: float = 90.0
    agente_turnos_historial: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
