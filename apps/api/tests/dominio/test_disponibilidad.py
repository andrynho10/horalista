from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.disponibilidad import BloqueLibre, consultar_disponibilidad
from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.dominio.reservas import cancelar_reserva
from tests.dominio.factories import (
    AHORA,
    LUNES,
    MARTES,
    SABADO,
    TELEFONO,
    Agenda,
    crear_agenda,
    en,
    reservar,
)


async def _consultar(
    session: AsyncSession,
    agenda: Agenda,
    *,
    servicio_id: int | None = None,
    desde: date = LUNES,
    hasta: date = LUNES,
    profesional_id: int | None = None,
) -> list[BloqueLibre]:
    return await consultar_disponibilidad(
        session,
        negocio_id=agenda.negocio.id,
        servicio_id=servicio_id or agenda.corte.id,
        desde=desde,
        hasta=hasta,
        ahora=AHORA,
        profesional_id=profesional_id,
    )


async def test_monday_slots_come_only_from_professionals_working_that_day(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)

    bloques = await _consultar(session, agenda)

    assert {b.profesional_nombre for b in bloques} == {"Ana"}  # Beto works only on Saturdays
    assert bloques[0].inicio == en(LUNES, "10:00")
    assert bloques[-1].inicio == en(LUNES, "18:30")


async def test_each_slot_lasts_the_service_duration(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    bloques = await _consultar(session, agenda, servicio_id=agenda.color.id)

    assert all(b.fin - b.inicio == timedelta(minutes=90) for b in bloques)
    assert bloques[-1].inicio == en(LUNES, "17:30")


async def test_saturday_shows_only_who_works_saturdays(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)

    bloques = await _consultar(session, agenda, desde=SABADO, hasta=SABADO)

    assert {b.profesional_nombre for b in bloques} == {"Beto"}  # Ana does not work Saturdays


async def test_filter_by_professional(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    bloques = await _consultar(
        session, agenda, desde=LUNES, hasta=SABADO, profesional_id=agenda.beto.id
    )

    assert bloques
    assert all(b.profesional_id == agenda.beto.id for b in bloques)


async def test_professional_who_does_not_offer_the_service_is_an_error(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)

    with pytest.raises(ErrorDominio) as error:
        await _consultar(
            session, agenda, servicio_id=agenda.color.id, profesional_id=agenda.beto.id
        )
    assert error.value.codigo == CodigoError.SERVICIO_NO_OFRECIDO


async def test_confirmed_booking_removes_slot_and_cancelled_one_gives_it_back(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "11:00"))

    inicios = {b.inicio for b in await _consultar(session, agenda, desde=MARTES, hasta=MARTES)}
    assert en(MARTES, "11:00") not in inicios
    assert en(MARTES, "11:30") in inicios

    await cancelar_reserva(
        session, negocio_id=agenda.negocio.id, reserva_id=reserva.id, telefono=TELEFONO, ahora=AHORA
    )
    assert en(MARTES, "11:00") in {
        b.inicio for b in await _consultar(session, agenda, desde=MARTES, hasta=MARTES)
    }


async def test_inactive_service_is_not_bookable(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    with pytest.raises(ErrorDominio) as error:
        await _consultar(session, agenda, servicio_id=agenda.inactivo.id)
    assert error.value.codigo == CodigoError.SERVICIO_NO_ENCONTRADO


async def test_service_from_another_business_is_not_found(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    otra = await crear_agenda(session)

    with pytest.raises(ErrorDominio) as error:
        await _consultar(session, agenda, servicio_id=otra.corte.id)
    assert error.value.codigo == CodigoError.SERVICIO_NO_ENCONTRADO


@pytest.mark.parametrize(
    ("desde_offset", "hasta_offset"),
    [(0, 14), (3, 2)],  # 15 days is too many; end before start
)
async def test_invalid_ranges_are_rejected(
    session: AsyncSession, desde_offset: int, hasta_offset: int
) -> None:
    agenda = await crear_agenda(session)

    with pytest.raises(ErrorDominio) as error:
        await _consultar(
            session,
            agenda,
            desde=LUNES + timedelta(days=desde_offset),
            hasta=LUNES + timedelta(days=hasta_offset),
        )
    assert error.value.codigo == CodigoError.RANGO_INVALIDO


async def test_business_without_professionals_for_service_returns_empty(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    agenda.ana.activo = False
    agenda.beto.activo = False
    await session.flush()

    assert await _consultar(session, agenda, desde=LUNES, hasta=SABADO) == []
