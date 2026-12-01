"""Application settings, read once from environment variables (and an optional .env file)."""

from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The whole system reasons in Chilean local time. Storage is always UTC (timestamptz);
# conversion happens only at the edges (schedules, user-facing text).
TIMEZONE = ZoneInfo("America/Santiago")

NombreProveedor = Literal["fake", "anthropic", "openai", "ollama"]
Esfuerzo = Literal["low", "medium", "high", "xhigh", "max"]
# local = multilingual model on CPU; hash = word overlap only (tests); none = full-text search.
NombreEmbeddings = Literal["local", "hash", "none"]
SECRETO_DESARROLLO = "solo-para-desarrollo-cambiar-en-produccion"


def url_asyncpg(url: str) -> str:
    """Accept a database URL as hosting providers give it (e.g. Neon's
    `postgresql://...?sslmode=require&channel_binding=require`) and adapt it to asyncpg: the
    driver name goes in the scheme, `sslmode` is called `ssl`, and `channel_binding` is not
    supported (the connection is still encrypted)."""
    partes = urlsplit(url)
    esquema = partes.scheme
    if esquema in ("postgres", "postgresql"):
        esquema = "postgresql+asyncpg"
    parametros = []
    for clave, valor in parse_qsl(partes.query):
        if clave == "channel_binding":
            continue
        parametros.append(("ssl" if clave == "sslmode" else clave, valor))
    return urlunsplit(partes._replace(scheme=esquema, query=urlencode(parametros)))


class Settings(BaseSettings):
    # env_ignore_empty: Docker Compose and copied .env files pass unset variables as "". Without
    # it, an empty SESSION_SECRET would sign cookies with an empty key and an empty
    # ADMIN_DEMO_PASSWORD would become the demo password.
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"), extra="ignore", env_ignore_empty=True
    )

    database_url: str = "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista"
    test_database_url: str = (
        "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista_test"
    )
    # Evals run against their own database (created and migrated by the runner); every scenario
    # is rolled back, so it never fills up.
    evals_database_url: str = (
        "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista_evals"
    )

    @field_validator("database_url", "test_database_url", "evals_database_url")
    @classmethod
    def _para_asyncpg(cls, url: str) -> str:
        return url_asyncpg(url)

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

    # --- Admin panel and web ---
    # Signs the admin session cookie. Must be set to a long random value outside development.
    session_secret: SecretStr = SecretStr(SECRETO_DESARROLLO)
    sesion_horas: int = 8
    # Secure cookies need HTTPS; off for http://localhost.
    cookie_secure: bool = False
    # Browser origins allowed to call the API directly (the web app proxies /api in practice).
    cors_origins: list[str] = ["http://localhost:3000"]
    # Password of the demo admin users created by the seed (fictional demo, see README).
    admin_demo_password: SecretStr = SecretStr("demo1234")

    # --- Public demo limits (empty = unlimited, the default for local development) ---
    # Each chat message may cost tokens. Per visitor IP and in total, per UTC day.
    demo_mensajes_ip_dia: int | None = None
    demo_mensajes_total_dia: int | None = None
    demo_conversaciones_ip_dia: int | None = None
    login_intentos_ip_hora: int = 10
    # Shared with the web app: proves the visitor-IP header comes from it (see limites.py).
    proxy_secret: SecretStr | None = None

    # --- MCP server ---
    # Slug of the business the MCP server acts for (or pass --negocio). Fixed per process: the
    # model can never choose it.
    mcp_negocio: str | None = None

    # --- Agent limits ---
    agente_max_pasos: int = 6
    agente_timeout_s: float = 90.0
    agente_turnos_historial: int = 10


def validar_produccion(settings: Settings) -> None:
    """Refuse to start in production with the development secret or insecure cookies."""
    if settings.app_env != "production":
        return
    if settings.session_secret.get_secret_value() == SECRETO_DESARROLLO:
        raise RuntimeError("SESSION_SECRET must be set in production.")
    if not settings.cookie_secure:
        raise RuntimeError("COOKIE_SECURE must be true in production (HTTPS).")
    if settings.llm_provider != "fake" and settings.demo_mensajes_total_dia is None:
        # A public demo with a paid model and no daily cap has no upper bound on the bill.
        raise RuntimeError("DEMO_MENSAJES_TOTAL_DIA must be set in production with a real model.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
