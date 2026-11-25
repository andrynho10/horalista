"""Database-level guardrails. These are the last line of defence: even if the domain layer had
a bug, Postgres must reject these rows."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import TIMEZONE
from horalista.models import Cliente, EstadoReserva, Negocio, Origen, Profesional, Reserva, Servicio


async def _agenda_minima(session: AsyncSession) -> tuple[Negocio, Servicio, Profesional, Cliente]:
    negocio = Negocio(
        slug="test", nombre="Test", rubro="test", direccion="x", comuna="x", telefono="+56900000999"
    )
    servicio = Servicio(negocio=negocio, nombre="Corte", duracion_min=30, precio_clp=10000)
    profesional = Profesional(negocio=negocio, nombre="Ana")
    cliente = Cliente(negocio=negocio, nombre="Juan", telefono="+56900000010")
    session.add_all([negocio, servicio, profesional, cliente])
    await session.flush()
    return negocio, servicio, profesional, cliente


def _reserva(
    negocio: Negocio,
    servicio: Servicio,
    profesional: Profesional,
    cliente: Cliente,
    inicio: datetime,
    minutos: int = 30,
) -> Reserva:
    return Reserva(
        negocio=negocio,
        servicio=servicio,
        profesional=profesional,
        cliente=cliente,
        inicio=inicio,
        fin=inicio + timedelta(minutes=minutos),
        origen=Origen.ADMIN,
    )


INICIO = datetime(2030, 3, 5, 10, 0, tzinfo=TIMEZONE)


async def test_overlapping_confirmed_bookings_are_rejected(session: AsyncSession) -> None:
    n, s, p, c = await _agenda_minima(session)
    session.add(_reserva(n, s, p, c, INICIO))
    await session.flush()

    # 10:15-10:45 overlaps 10:00-10:30 for the same professional.
    session.add(_reserva(n, s, p, c, INICIO + timedelta(minutes=15)))
    with pytest.raises(IntegrityError, match="reserva_sin_solape"):
        await session.flush()


async def test_back_to_back_bookings_are_allowed(session: AsyncSession) -> None:
    n, s, p, c = await _agenda_minima(session)
    session.add(_reserva(n, s, p, c, INICIO))
    session.add(_reserva(n, s, p, c, INICIO + timedelta(minutes=30)))

    await session.flush()  # half-open ranges: 10:00-10:30 and 10:30-11:00 do not overlap


async def test_cancelled_booking_frees_the_slot(session: AsyncSession) -> None:
    n, s, p, c = await _agenda_minima(session)
    cancelada = _reserva(n, s, p, c, INICIO)
    cancelada.estado = EstadoReserva.CANCELADA
    session.add(cancelada)
    session.add(_reserva(n, s, p, c, INICIO))

    await session.flush()


async def test_booking_must_end_after_it_starts(session: AsyncSession) -> None:
    n, s, p, c = await _agenda_minima(session)
    session.add(_reserva(n, s, p, c, INICIO, minutos=0))

    with pytest.raises(IntegrityError, match="ck_reserva_rango_valido"):
        await session.flush()


@pytest.mark.parametrize("telefono", ["912345678", "+56212345678", "+5691234567", "+569123456789"])
async def test_non_chilean_mobile_phone_is_rejected(session: AsyncSession, telefono: str) -> None:
    negocio, *_ = await _agenda_minima(session)
    session.add(Cliente(negocio=negocio, nombre="X", telefono=telefono))

    with pytest.raises(IntegrityError, match="ck_cliente_telefono_chileno"):
        await session.flush()
