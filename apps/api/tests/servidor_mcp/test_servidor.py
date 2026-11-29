"""MCP server, end to end through a real MCP client.

Most tests connect the client in memory to the same server object that stdio serves, sharing
the test transaction. One test starts the real process and talks to it over stdio.
"""

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import pytest
from mcp import Client, StdioServerParameters
from mcp.types import CallToolResult
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from horalista.dominio.errores import ErrorDominio
from horalista.herramientas.catalogo import REGISTRO
from horalista.models import AccionPropuesta, EstadoAccion, EstadoReserva, Negocio, Origen, Reserva
from horalista.servidor_mcp.servidor import ConfigMCP, crear_servidor
from tests.conftest import API_DIR, TEST_DB_URL
from tests.dominio.factories import (
    AHORA,
    MARTES,
    OTRO_TELEFONO,
    TELEFONO,
    Agenda,
    crear_agenda,
    en,
    reservar,
)


def _config(session: AsyncSession, slug: str) -> ConfigMCP:
    @asynccontextmanager
    async def misma_sesion() -> AsyncIterator[AsyncSession]:
        yield session  # every call shares the test transaction (rolled back at the end)

    return ConfigMCP(negocio_slug=slug, fabrica=misma_sesion, reloj=lambda: AHORA)


@pytest.fixture
async def agenda(session: AsyncSession) -> Agenda:
    return await crear_agenda(session)


@asynccontextmanager
async def conectar(session: AsyncSession, agenda: Agenda) -> AsyncIterator[Client]:
    """A context manager, not a fixture: anyio requires the client to be opened and closed in
    the same task, and pytest-asyncio sets up and tears down fixtures in different ones."""
    servidor = await crear_servidor(_config(session, agenda.negocio.slug))
    async with Client(servidor) as cliente:
        yield cliente


def _datos(resultado: CallToolResult) -> dict[str, Any]:
    assert isinstance(resultado.structured_content, dict)
    return resultado.structured_content


def _reserva(agenda: Agenda, **cambios: Any) -> dict[str, Any]:
    return {
        "servicio_id": agenda.corte.id,
        "profesional_id": agenda.ana.id,
        "inicio": en(MARTES, "10:00").isoformat(),
        "cliente_nombre": "Juan Pérez",
        "cliente_telefono": TELEFONO,
        **cambios,
    }


async def _contar(session: AsyncSession, modelo: Any, negocio: Negocio) -> int:
    total = await session.scalar(
        select(func.count()).select_from(modelo).where(modelo.negocio_id == negocio.id)
    )
    return total or 0


async def test_lists_the_shared_tools_without_the_chat_only_one(
    session: AsyncSession, agenda: Agenda
) -> None:
    async with conectar(session, agenda) as cliente:
        herramientas = {h.name: h for h in (await cliente.list_tools()).tools}

    assert set(herramientas) == {
        "buscar_servicios",
        "listar_profesionales",
        "consultar_disponibilidad",
        "crear_reserva",
        "reprogramar_reserva",
        "cancelar_reserva",
        "buscar_reservas_cliente",
        "responder_faq",
    }
    assert herramientas["consultar_disponibilidad"].annotations is not None
    assert herramientas["consultar_disponibilidad"].annotations.read_only_hint is True
    cancelar = herramientas["cancelar_reserva"]
    assert cancelar.annotations is not None
    assert cancelar.annotations.destructive_hint is True
    assert cancelar.description is not None and "propuesta" in cancelar.description
    # The business is not a parameter: the model cannot name another one.
    assert all("negocio_id" not in h.input_schema["properties"] for h in herramientas.values())


async def test_the_business_comes_from_the_configuration(
    session: AsyncSession, agenda: Agenda
) -> None:
    otra = await crear_agenda(session)

    async with conectar(session, agenda) as cliente:
        servicios = _datos(await cliente.call_tool("buscar_servicios", {}))["servicios"]
        intento = await cliente.call_tool("buscar_servicios", {"negocio_id": otra.negocio.id})

    assert {s["servicio_id"] for s in servicios} == {agenda.corte.id, agenda.color.id}
    assert intento.is_error
    assert _datos(intento)["error"] == "argumentos_invalidos"


async def test_booking_is_a_dry_run_first_then_saved_with_origin_mcp(
    session: AsyncSession, agenda: Agenda
) -> None:
    async with conectar(session, agenda) as cliente:
        ensayo = await cliente.call_tool("crear_reserva", _reserva(agenda))
        tras_ensayo = await _contar(session, Reserva, agenda.negocio)
        final = await cliente.call_tool("crear_reserva", {**_reserva(agenda), "confirmado": True})

    assert _datos(ensayo)["estado"] == "requiere_confirmacion"
    assert "martes 5 de marzo a las 10:00" in _datos(ensayo)["resumen"]
    assert tras_ensayo == 0
    assert not final.is_error
    reserva = await session.get_one(Reserva, _datos(final)["reserva_id"])
    assert reserva.origen == Origen.MCP
    assert reserva.estado == EstadoReserva.CONFIRMADA


async def test_cancelling_only_creates_a_proposal(session: AsyncSession, agenda: Agenda) -> None:
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    async with conectar(session, agenda) as cliente:
        resultado = await cliente.call_tool(
            "cancelar_reserva",
            {"reserva_id": reserva.id, "telefono": TELEFONO, "confirmado": True},
        )

    assert not resultado.is_error
    assert _datos(resultado)["estado"] == "pendiente_aprobacion"
    await session.refresh(reserva)
    assert reserva.estado == EstadoReserva.CONFIRMADA  # untouched until someone approves
    accion = await session.get_one(AccionPropuesta, _datos(resultado)["accion_id"])
    assert accion.estado == EstadoAccion.PENDIENTE
    assert accion.negocio_id == agenda.negocio.id
    assert accion.conversacion_id is None


async def test_a_wrong_phone_is_refused_before_becoming_a_proposal(
    session: AsyncSession, agenda: Agenda
) -> None:
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    async with conectar(session, agenda) as cliente:
        resultado = await cliente.call_tool(
            "cancelar_reserva", {"reserva_id": reserva.id, "telefono": OTRO_TELEFONO}
        )

    assert resultado.is_error
    assert await _contar(session, AccionPropuesta, agenda.negocio) == 0


async def test_domain_errors_come_back_as_readable_tool_errors(
    session: AsyncSession, agenda: Agenda
) -> None:
    async with conectar(session, agenda) as cliente:
        resultado = await cliente.call_tool(
            "crear_reserva", _reserva(agenda, inicio=en(MARTES, "21:00").isoformat())
        )

    assert resultado.is_error  # a tool result the model can read, not a protocol error
    assert _datos(resultado)["error"] == "fuera_de_horario"
    assert _datos(resultado)["mensaje"]


async def test_chat_only_tools_do_not_exist_here(session: AsyncSession, agenda: Agenda) -> None:
    async with conectar(session, agenda) as cliente:
        resultado = await cliente.call_tool("escalar_a_humano", {"motivo": "quiero hablar"})

    assert resultado.is_error
    assert _datos(resultado)["error"] == "herramienta_desconocida"
    assert "escalar_a_humano" not in _datos(resultado)["mensaje"].split("Disponibles:")[1]


async def test_a_bug_in_a_tool_is_reported_without_details(
    session: AsyncSession, agenda: Agenda, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def bug(*_: Any) -> Any:
        raise RuntimeError("detalle interno")

    monkeypatch.setitem(
        REGISTRO, "buscar_servicios", replace(REGISTRO["buscar_servicios"], ejecutar=bug)
    )

    async with conectar(session, agenda) as cliente:
        resultado = await cliente.call_tool("buscar_servicios", {})

    assert resultado.is_error
    assert _datos(resultado)["error"] == "error_interno"
    assert "detalle interno" not in str(resultado.content)


async def test_an_unknown_business_stops_the_server_at_start(session: AsyncSession) -> None:
    with pytest.raises(ErrorDominio):
        await crear_servidor(_config(session, "no-existe"))


# --- the real process over stdio ----------------------------------------------------------


def _parametros(slug: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "horalista.servidor_mcp", "--negocio", slug],
        env={
            "DATABASE_URL": TEST_DB_URL,
            "EMBEDDINGS_PROVIDER": "none",
            # The client passes only a minimal environment; keep coverage's, so the process is
            # measured too (pyproject: patch = ["subprocess"]).
            **{k: v for k, v in os.environ.items() if k.startswith("COVERAGE_")},
        },
        cwd=API_DIR,
    )


@pytest.fixture
async def negocio_guardado() -> AsyncIterator[str]:
    """A business committed for real: the server process cannot see the test transaction."""
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        agenda = await crear_agenda(session)
        await session.commit()
        slug, negocio_id = agenda.negocio.slug, agenda.negocio.id
    try:
        yield slug
    finally:
        async with AsyncSession(engine) as session:
            await session.execute(delete(Negocio).where(Negocio.id == negocio_id))  # cascades
            await session.commit()
        await engine.dispose()


async def test_the_real_process_speaks_mcp_over_stdio(negocio_guardado: str) -> None:
    # If anything but the protocol reached stdout (a print, a log line), the client would fail
    # to parse it and this test would break.
    async with Client(_parametros(negocio_guardado)) as cliente:
        herramientas = (await cliente.list_tools()).tools
        servicios = await cliente.call_tool("buscar_servicios", {})

    assert len(herramientas) == 8
    assert [s["nombre"] for s in _datos(servicios)["servicios"]] == ["Color", "Corte"]


def test_the_process_exits_with_an_error_for_an_unknown_business() -> None:
    parametros = _parametros("no-existe")
    proceso = subprocess.run(
        [parametros.command, *parametros.args],
        cwd=API_DIR,
        env={**_entorno_minimo(), **(parametros.env or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert proceso.returncode == 2
    assert proceso.stdout == ""  # stdout is reserved for the protocol
    assert "no existe" in proceso.stderr


def _entorno_minimo() -> dict[str, str]:
    from mcp.client.stdio import get_default_environment

    return get_default_environment()
