"""FastAPI application entry point."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from horalista import logs
from horalista.api.admin import router as router_admin
from horalista.api.conversaciones import router as router_chat
from horalista.config import get_settings, validar_produccion
from horalista.db import get_session


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    validar_produccion(settings)
    logs.configurar_logs(settings.log_level)
    yield


app = FastAPI(
    title="HoraLista API",
    version="0.1.0",
    description="Booking assistant for small businesses. Portfolio project, fictional data.",
    lifespan=lifespan,
)
app.include_router(router_chat)
app.include_router(router_admin)
# The web app calls the API through its own /api proxy (same origin), so CORS only matters for
# direct calls from an allowed origin. Credentials allowed for the admin cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@app.middleware("http")
async def request_id(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Tag every log line of a request with one id, and return it to the client."""
    valor = request.headers.get("x-request-id") or uuid4().hex
    token = logs.request_id.set(valor)
    try:
        respuesta = await call_next(request)
    finally:
        logs.request_id.reset(token)
    respuesta.headers["X-Request-ID"] = valor
    return respuesta


@app.get("/health", tags=["ops"])
async def health(session: SessionDep) -> JSONResponse:
    """Liveness + database check. Returns 503 if the database is unreachable."""
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)
    return JSONResponse({"status": "ok", "database": "ok"})
