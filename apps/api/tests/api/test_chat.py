"""Public chat API, including the SSE stream, end to end with a scripted model."""

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.agente.proveedores.fake import FakeProvider, herramienta, texto
from horalista.agente.tipos import Mensaje, RespuestaModelo
from horalista.api.deps import get_fabrica_sesiones, get_proveedor, get_reloj
from horalista.main import app
from tests.dominio.factories import AHORA, Agenda, crear_agenda


@pytest.fixture
def proveedor() -> FakeProvider:
    return FakeProvider([])


@pytest.fixture
async def api(session: AsyncSession, proveedor: FakeProvider) -> AsyncIterator[AsyncClient]:
    @asynccontextmanager
    async def misma_sesion() -> AsyncIterator[AsyncSession]:
        yield session  # every request shares the test transaction (rolled back at the end)

    app.dependency_overrides[get_fabrica_sesiones] = lambda: misma_sesion
    app.dependency_overrides[get_proveedor] = lambda: proveedor
    app.dependency_overrides[get_reloj] = lambda: lambda: AHORA
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cliente:
        yield cliente
    app.dependency_overrides.clear()


def _eventos(cuerpo: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Parse an SSE body into (event, data) pairs, the way a browser client would."""
    for bloque in cuerpo.strip().split("\n\n"):
        lineas = dict(linea.split(": ", 1) for linea in bloque.splitlines())
        yield lineas["event"], json.loads(lineas["data"])


async def _nueva_conversacion(api: AsyncClient, agenda: Agenda) -> str:
    respuesta = await api.post(f"/negocios/{agenda.negocio.slug}/conversaciones")
    assert respuesta.status_code == 201
    return str(respuesta.json()["id"])


async def test_public_business_info(api: AsyncClient, session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    respuesta = await api.get(f"/negocios/{agenda.negocio.slug}")

    assert respuesta.status_code == 200
    assert respuesta.json()["nombre"] == "Peluquería Test"
    assert "telefono" not in respuesta.json()


async def test_unknown_business_is_404(api: AsyncClient) -> None:
    assert (await api.get("/negocios/no-existe")).status_code == 404
    assert (await api.post("/negocios/no-existe/conversaciones")).status_code == 404


async def test_message_streams_agent_events_and_is_stored(
    api: AsyncClient, session: AsyncSession, proveedor: FakeProvider
) -> None:
    agenda = await crear_agenda(session)
    conversacion = await _nueva_conversacion(api, agenda)
    proveedor.agregar(herramienta("buscar_servicios", {}), texto("Tenemos Corte y Color."))

    respuesta = await api.post(
        f"/conversaciones/{conversacion}/mensajes", json={"texto": "¿qué servicios tienen?"}
    )

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/event-stream")
    # Without no-transform the Next.js proxy gzips the stream and delivers it all at the end.
    assert "no-transform" in respuesta.headers["cache-control"]
    eventos = list(_eventos(respuesta.text))
    assert [e for e, _ in eventos] == [
        "turno_inicio",
        "pensando",
        "herramienta_inicio",
        "herramienta_fin",
        "pensando",
        "mensaje",
        "fin",
    ]
    assert eventos[-2][1] == {"texto": "Tenemos Corte y Color."}
    assert eventos[-1][1]["resultado"] == "completado"

    historial = (await api.get(f"/conversaciones/{conversacion}/mensajes")).json()
    assert [(m["rol"], m["texto"]) for m in historial] == [
        ("usuario", "¿qué servicios tienen?"),
        ("asistente", "Tenemos Corte y Color."),
    ]


async def test_unknown_conversation_is_404(api: AsyncClient) -> None:
    url = "/conversaciones/00000000-0000-0000-0000-000000000000/mensajes"

    assert (await api.post(url, json={"texto": "hola"})).status_code == 404
    assert (await api.get(url)).status_code == 404


@pytest.mark.parametrize("cuerpo", [{"texto": ""}, {"texto": "x" * 1001}, {}])
async def test_invalid_message_is_422(
    api: AsyncClient, session: AsyncSession, cuerpo: dict[str, str]
) -> None:
    conversacion = await _nueva_conversacion(api, await crear_agenda(session))

    respuesta = await api.post(f"/conversaciones/{conversacion}/mensajes", json=cuerpo)

    assert respuesta.status_code == 422


async def test_unexpected_crash_ends_the_stream_with_an_error_event(
    api: AsyncClient, session: AsyncSession, proveedor: FakeProvider
) -> None:
    conversacion = await _nueva_conversacion(api, await crear_agenda(session))

    def bug(_: list[Mensaje]) -> RespuestaModelo:
        raise RuntimeError("bug inesperado")  # not an ErrorProveedor: a real bug

    proveedor.agregar(bug)

    respuesta = await api.post(f"/conversaciones/{conversacion}/mensajes", json={"texto": "hola"})

    eventos = list(_eventos(respuesta.text))
    assert eventos[-1] == ("error", {"mensaje": "Ocurrió un error inesperado."})
    assert "bug inesperado" not in respuesta.text


async def test_every_response_carries_a_request_id(api: AsyncClient) -> None:
    propio = await api.get("/negocios/no-existe", headers={"X-Request-ID": "abc123"})
    generado = await api.get("/negocios/no-existe")

    assert propio.headers["X-Request-ID"] == "abc123"
    assert len(generado.headers["X-Request-ID"]) == 32
