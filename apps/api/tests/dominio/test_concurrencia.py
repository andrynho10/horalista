"""Two customers ask for the same slot at the same moment.

These tests use real, separate database connections that COMMIT, because the race only exists
between independent transactions. They clean up after themselves.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from horalista.dominio import reservas as modulo_reservas
from horalista.dominio.disponibilidad import Intervalo
from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.models import EstadoReserva, Negocio, Profesional, Reserva
from tests.conftest import TEST_DB_URL
from tests.dominio.factories import MARTES, Agenda, crear_agenda, en, reservar

TELEFONOS = ["+56900000031", "+56900000032"]


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(TEST_DB_URL)
    yield engine
    await engine.dispose()


@pytest.fixture
async def agenda_compartida(engine: AsyncEngine) -> AsyncIterator[Agenda]:
    fabrica = async_sessionmaker(engine, expire_on_commit=False)
    async with fabrica() as session:
        agenda = await crear_agenda(session)
        await session.commit()
    yield agenda
    async with fabrica() as session:
        await session.execute(delete(Negocio).where(Negocio.id == agenda.negocio.id))
        await session.commit()


async def _intentar(engine: AsyncEngine, agenda: Agenda, telefono: str) -> str:
    """One customer's request in its own transaction. Returns 'ok' or the error code."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        try:
            await reservar(session, agenda, en(MARTES, "10:00"), telefono=telefono)
            await session.commit()
            return "ok"
        except ErrorDominio as error:
            await session.rollback()
            return error.codigo.value


async def _confirmadas(engine: AsyncEngine, agenda: Agenda) -> int:
    async with async_sessionmaker(engine)() as session:
        total = await session.scalar(
            select(func.count())
            .select_from(Reserva)
            .where(
                Reserva.negocio_id == agenda.negocio.id,
                Reserva.estado == EstadoReserva.CONFIRMADA,
            )
        )
    return total or 0


async def test_only_one_of_two_simultaneous_requests_wins(
    engine: AsyncEngine, agenda_compartida: Agenda
) -> None:
    resultados = await asyncio.gather(*(_intentar(engine, agenda_compartida, t) for t in TELEFONOS))

    assert sorted(resultados) == [CodigoError.HORARIO_OCUPADO.value, "ok"]
    assert await _confirmadas(engine, agenda_compartida) == 1


async def test_database_constraint_wins_even_if_the_python_check_is_skipped(
    engine: AsyncEngine, agenda_compartida: Agenda, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate the worst race: both requests pass the friendly pre-check. Only the
    EXCLUDE constraint stands between us and a double booking."""

    async def sin_verificar(*_: AsyncEngine | Profesional | Intervalo | int | None) -> None:
        return None

    monkeypatch.setattr(modulo_reservas, "_validar_sin_solape", sin_verificar)

    resultados = await asyncio.gather(*(_intentar(engine, agenda_compartida, t) for t in TELEFONOS))

    assert sorted(resultados) == [CodigoError.HORARIO_OCUPADO.value, "ok"]
    assert await _confirmadas(engine, agenda_compartida) == 1
