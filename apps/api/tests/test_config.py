"""Settings that adapt to how hosting providers hand out values."""

from horalista.config import Settings, url_asyncpg


def test_a_neon_url_is_adapted_to_asyncpg() -> None:
    neon = (
        "postgresql://usuario:clave@ep-demo-123.sa-east-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )

    assert url_asyncpg(neon) == (
        "postgresql+asyncpg://usuario:clave@ep-demo-123.sa-east-1.aws.neon.tech/neondb?ssl=require"
    )


def test_an_asyncpg_url_is_left_as_it_is() -> None:
    local = "postgresql+asyncpg://horalista:horalista@localhost:5432/horalista"

    assert url_asyncpg(local) == local
    assert url_asyncpg("postgres://u:p@host/db") == "postgresql+asyncpg://u:p@host/db"


def test_settings_apply_it() -> None:
    settings = Settings(database_url="postgresql://u:p@host/db?sslmode=require")

    assert settings.database_url == "postgresql+asyncpg://u:p@host/db?ssl=require"
