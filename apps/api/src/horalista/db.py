"""Database engine and session factory (SQLAlchemy 2, async)."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from horalista.config import get_settings


def build_engine(url: str) -> AsyncEngine:
    # pool_pre_ping avoids errors after the DB closes idle connections (common on Neon).
    return create_async_engine(url, pool_pre_ping=True)


engine = build_engine(get_settings().database_url)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    async with SessionFactory() as session:
        yield session
