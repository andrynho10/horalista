"""Usage limits of the public demo (chat) and of the admin login."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from horalista.agente.proveedores.fake import FakeProvider, texto
from horalista.api.deps import get_fabrica_sesiones, get_proveedor, get_reloj
from horalista.config import Settings, get_settings, validar_produccion
from horalista.db import get_session
from horalista.limites import (
    DIA,
    HEADER_IP,
    HEADER_SECRETO,
    Limite,
    consumir,
    huella,
    inicio_ventana,
    ip_cliente,
    podar,
)
from horalista.main import app
from horalista.models import ContadorUso
from tests.dominio.factories import AHORA, crear_agenda

SECRETO = "secreto-compartido-con-la-web"


def _settings(**valores: Any) -> Settings:
    # Explicit values: the developer's .env must not change what these tests check.
    return Settings(llm_provider="fake", proxy_secret=SECRETO, **valores)


def _request(cliente: str, headers: dict[str, str] | None = None) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.encode(), v.encode()) for k, v in (headers or {}).items()],
            "client": (cliente, 1234),
        }
    )


# --- counting -------------------------------------------------------------------------------


def test_windows_are_aligned_to_utc() -> None:
    momento = datetime(2026, 12, 1, 15, 42, tzinfo=UTC)

    assert inicio_ventana(momento, DIA) == datetime(2026, 12, 1, tzinfo=UTC)
    assert inicio_ventana(momento, timedelta(hours=1)) == datetime(2026, 12, 1, 15, tzinfo=UTC)


async def test_counts_up_to_the_maximum_per_key_and_window(session: AsyncSession) -> None:
    limite = Limite("prueba", 2, DIA)

    usos = [await consumir(session, limite, "a", AHORA) for _ in range(3)]
    otra_clave = await consumir(session, limite, "b", AHORA)
    otro_dia = await consumir(session, limite, "a", AHORA + DIA)

    assert usos == [True, True, False]
    assert otra_clave is True
    assert otro_dia is True


async def test_old_windows_are_pruned(session: AsyncSession) -> None:
    limite = Limite("prueba", 5, DIA)
    await consumir(session, limite, "a", AHORA - 3 * DIA)
    await consumir(session, limite, "a", AHORA)

    await podar(session, AHORA)

    assert await session.scalar(select(func.count()).select_from(ContadorUso)) == 1


# --- visitor IP -----------------------------------------------------------------------------


def test_the_ip_header_is_trusted_only_with_the_shared_secret() -> None:
    settings = _settings()
    del_proxy = {HEADER_SECRETO: SECRETO, HEADER_IP: "200.1.2.3"}
    falsificado = {HEADER_SECRETO: "adivinado", HEADER_IP: "200.1.2.3"}

    assert ip_cliente(_request("10.0.0.1", del_proxy), settings) == "200.1.2.3"
    assert ip_cliente(_request("10.0.0.1", falsificado), settings) == "10.0.0.1"
    assert ip_cliente(_request("10.0.0.1", {HEADER_IP: "200.1.2.3"}), settings) == "10.0.0.1"
    assert ip_cliente(_request("10.0.0.1", del_proxy), Settings()) == "10.0.0.1"  # no secret


def test_ips_are_stored_as_a_keyed_hash() -> None:
    settings = _settings()

    assert huella("200.1.2.3", settings) == huella("200.1.2.3", settings)
    assert huella("200.1.2.3", settings) != huella("200.1.2.4", settings)
    assert "200" not in huella("200.1.2.3", settings)


# --- endpoints ------------------------------------------------------------------------------


@pytest.fixture
async def configurar(session: AsyncSession) -> AsyncIterator[Any]:
    """Returns a function that starts an API client with the given limits."""

    @asynccontextmanager
    async def misma_sesion() -> AsyncIterator[AsyncSession]:
        yield session

    async def sesion() -> AsyncIterator[AsyncSession]:
        yield session

    proveedor = FakeProvider([])
    app.dependency_overrides[get_fabrica_sesiones] = lambda: misma_sesion
    app.dependency_overrides[get_session] = sesion
    app.dependency_overrides[get_proveedor] = lambda: proveedor
    app.dependency_overrides[get_reloj] = lambda: lambda: AHORA

    @asynccontextmanager
    async def cliente(**limites: Any) -> AsyncIterator[tuple[AsyncClient, FakeProvider]]:
        app.dependency_overrides[get_settings] = lambda: _settings(**limites)
        transporte = ASGITransport(app=app)
        async with AsyncClient(transport=transporte, base_url="http://test") as api:
            yield api, proveedor

    yield cliente
    app.dependency_overrides.clear()


def _desde(ip: str) -> dict[str, str]:
    return {HEADER_SECRETO: SECRETO, HEADER_IP: ip}


async def test_messages_are_limited_per_visitor(configurar: Any, session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    async with configurar(demo_mensajes_ip_dia=2) as (api, proveedor):
        conversacion = (await api.post(f"/negocios/{agenda.negocio.slug}/conversaciones")).json()
        url = f"/conversaciones/{conversacion['id']}/mensajes"
        proveedor.agregar(texto("uno"), texto("dos"), texto("tres"))

        estados = [
            (await api.post(url, json={"texto": "hola"}, headers=_desde("200.0.0.1"))).status_code
            for _ in range(3)
        ]
        otro_visitante = await api.post(url, json={"texto": "hola"}, headers=_desde("200.0.0.2"))

    assert estados == [200, 200, 429]
    assert otro_visitante.status_code == 200


async def test_the_daily_total_caps_every_visitor(configurar: Any, session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    async with configurar(demo_mensajes_ip_dia=5, demo_mensajes_total_dia=1) as (api, proveedor):
        conversacion = (await api.post(f"/negocios/{agenda.negocio.slug}/conversaciones")).json()
        url = f"/conversaciones/{conversacion['id']}/mensajes"
        proveedor.agregar(texto("uno"))

        primero = await api.post(url, json={"texto": "hola"}, headers=_desde("200.0.0.1"))
        segundo = await api.post(url, json={"texto": "hola"}, headers=_desde("200.0.0.2"))

    assert primero.status_code == 200
    assert segundo.status_code == 429
    assert "límite" in segundo.json()["detail"]


async def test_new_conversations_are_limited_per_visitor(
    configurar: Any, session: AsyncSession
) -> None:
    agenda = await crear_agenda(session)
    async with configurar(demo_conversaciones_ip_dia=1) as (api, _):
        url = f"/negocios/{agenda.negocio.slug}/conversaciones"
        estados = [(await api.post(url, headers=_desde("200.0.0.1"))).status_code for _ in range(2)]

    assert estados == [201, 429]


async def test_login_attempts_are_limited_even_when_they_fail(configurar: Any) -> None:
    async with configurar(login_intentos_ip_hora=2) as (api, _):
        estados = [
            (
                await api.post(
                    "/admin/login",
                    json={"usuario": "nadie", "password": "x"},
                    headers=_desde("200.0.0.1"),
                )
            ).status_code
            for _ in range(3)
        ]

    assert estados == [401, 401, 429]


def test_production_with_a_real_model_needs_a_daily_cap() -> None:
    base = {"app_env": "production", "session_secret": "x" * 40, "cookie_secure": True}

    with pytest.raises(RuntimeError, match="DEMO_MENSAJES_TOTAL_DIA"):
        validar_produccion(Settings(llm_provider="anthropic", **base))
    validar_produccion(Settings(llm_provider="anthropic", demo_mensajes_total_dia=300, **base))
