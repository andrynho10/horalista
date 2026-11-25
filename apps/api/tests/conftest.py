"""Test fixtures.

Strategy:
- A dedicated database (TEST_DATABASE_URL) is created if missing and migrated once per test
  run with the real Alembic migrations, so migrations are tested too.
- Each test runs inside a transaction that is rolled back at the end: tests never see each
  other's data and nothing needs manual cleanup.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from horalista.config import get_settings
from horalista.db import get_session
from horalista.main import app

API_DIR = Path(__file__).resolve().parents[1]
TEST_DB_URL = get_settings().test_database_url


async def _create_database_if_missing(url: str) -> None:
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    """Sync fixture on purpose: Alembic's env.py starts its own event loop."""
    asyncio.run(_create_database_if_missing(TEST_DB_URL))
    config = Config(str(API_DIR / "alembic.ini"))
    config.attributes["database_url"] = TEST_DB_URL
    command.downgrade(config, "base")  # start from scratch every run
    command.upgrade(config, "head")


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with engine.connect() as conn:
        outer = await conn.begin()
        # Code under test may call commit(); with savepoints that only releases a savepoint
        # and the outer transaction still rolls everything back.
        async with AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as s:
            yield s
        await outer.rollback()
    await engine.dispose()


@pytest.fixture
async def client(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def _override() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
