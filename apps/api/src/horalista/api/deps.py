"""FastAPI dependencies. Tests override these to inject a test session, a fake model or a fixed
clock, without touching the production code paths."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession

from horalista.agente.loop import ConfigAgente
from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.proveedores.fabrica import crear_proveedor
from horalista.config import get_settings
from horalista.conocimiento.embeddings import Embedder, crear_embedder
from horalista.db import SessionFactory
from horalista.dominio.tiempo import ahora

FabricaSesiones = Callable[[], AbstractAsyncContextManager[AsyncSession]]
Reloj = Callable[[], datetime]


def get_fabrica_sesiones() -> FabricaSesiones:
    """A factory, not a session: a streaming response outlives the request handler, so it opens
    its own session inside the stream."""
    return SessionFactory


@lru_cache
def get_proveedor() -> LLMProvider:
    return crear_proveedor(get_settings())


@lru_cache
def get_embedder() -> Embedder | None:
    # Cached: the local model is loaded once per process, not once per request.
    return crear_embedder(get_settings())


def get_reloj() -> Reloj:
    return ahora


def get_config_agente() -> ConfigAgente:
    settings = get_settings()
    return ConfigAgente(
        max_pasos=settings.agente_max_pasos,
        timeout_s=settings.agente_timeout_s,
        turnos_historial=settings.agente_turnos_historial,
        embedder=get_embedder(),
    )
