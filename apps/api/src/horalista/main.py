"""FastAPI application entry point."""

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.db import get_session

app = FastAPI(
    title="HoraLista API",
    version="0.1.0",
    description="Booking assistant for small businesses. Portfolio project, fictional data.",
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@app.get("/health", tags=["ops"])
async def health(session: SessionDep) -> JSONResponse:
    """Liveness + database check. Returns 503 if the database is unreachable."""
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)
    return JSONResponse({"status": "ok", "database": "ok"})
