from collections.abc import Awaitable
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.errores import CodigoError, ErrorDominio, RequiereAprobacion
from horalista.dominio.reservas import (
    buscar_reservas_cliente,
    cancelar_reserva,
    crear_reserva,
    reprogramar_reserva,
)
from horalista.dominio.tiempo import a_local
from horalista.models import Cliente, EstadoReserva, Origen, Reserva
from tests.dominio.factories import (
    AHORA,
    DOMINGO,
    LUNES,
    MARTES,
    OTRO_TELEFONO,
    SABADO,
    TELEFONO,
    crear_agenda,
    en,
    reservar,
)


async def _codigo(llamada: Awaitable[object]) -> CodigoError:
    """Await a call that must fail with a domain error and return its code."""
    with pytest.raises(ErrorDominio) as error:
        await llamada
    return error.value.codigo


# --- crear_reserva: happy paths ----------------------------------------------------------


async def test_booking_is_created_with_end_from_service_duration(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    reserva = await reservar(session, agenda, en(MARTES, "10:00"), servicio=agenda.color)

    assert reserva.estado == EstadoReserva.CONFIRMADA
    assert reserva.fin - reserva.inicio == timedelta(minutes=90)
    assert a_local(reserva.inicio) == en(MARTES, "10:00")


async def test_new_customer_is_stored_with_normalised_phone(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    reserva = await reservar(session, agenda, en(MARTES, "10:00"), telefono="9 0000 0010")

    assert reserva.cliente.telefono == TELEFONO


async def test_returning_customer_is_reused_not_duplicated(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"), telefono="+56 9 0000 0010")

    total = await session.scalar(
        select(func.count()).select_from(Cliente).where(Cliente.negocio_id == agenda.negocio.id)
    )
    assert total == 1


async def test_booking_that_ends_exactly_at_closing_time_is_allowed(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    await reservar(session, agenda, en(MARTES, "18:30"))  # 18:30-19:00


async def test_back_to_back_bookings_are_allowed(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))

    await reservar(session, agenda, en(MARTES, "10:30"), telefono=OTRO_TELEFONO)


async def test_two_professionals_can_be_booked_at_the_same_time(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(SABADO, "10:00"), profesional=agenda.beto)
    agenda.ana.horarios[0].dia_semana = 5  # give Ana a Saturday block for this test
    await session.flush()

    await reservar(session, agenda, en(SABADO, "10:00"), telefono=OTRO_TELEFONO)


async def test_accepts_aware_datetimes_in_any_timezone(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    en_utc = en(MARTES, "10:00").astimezone(datetime.now().astimezone().tzinfo)

    reserva = await reservar(session, agenda, en_utc)

    assert a_local(reserva.inicio) == en(MARTES, "10:00")


# --- crear_reserva: guardrails -----------------------------------------------------------


async def test_cannot_book_in_the_past(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ahora = en(MARTES, "12:00")

    assert (
        await _codigo(reservar(session, agenda, en(MARTES, "11:00"), ahora=ahora))
        == CodigoError.EN_EL_PASADO
    )


async def test_cannot_book_starting_exactly_now(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ahora = en(MARTES, "11:00")

    assert (
        await _codigo(reservar(session, agenda, en(MARTES, "11:00"), ahora=ahora))
        == CodigoError.EN_EL_PASADO
    )


async def test_cannot_book_beyond_the_horizon(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    lejos = en(LUNES + timedelta(days=63), "10:00")

    assert await _codigo(reservar(session, agenda, lejos)) == CodigoError.DEMASIADO_LEJOS


@pytest.mark.parametrize(
    ("dia", "hora", "motivo"),
    [
        (MARTES, "09:45", "before opening"),
        (MARTES, "18:45", "ends after closing"),
        (MARTES, "13:45", "crosses lunch break"),
        (MARTES, "14:15", "inside lunch break"),
        (DOMINGO, "11:00", "day off"),
    ],
)
async def test_cannot_book_outside_working_hours(
    session: AsyncSession, dia: date, hora: str, motivo: str
) -> None:
    agenda = await crear_agenda(session)

    codigo = await _codigo(reservar(session, agenda, en(dia, hora)))

    assert codigo == CodigoError.FUERA_DE_HORARIO, motivo


async def test_out_of_hours_message_tells_the_real_schedule(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    with pytest.raises(ErrorDominio) as error:
        await reservar(session, agenda, en(MARTES, "20:00"))

    assert "de 10:00 a 14:00 y de 15:00 a 19:00" in error.value.mensaje


async def test_overlapping_booking_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"), servicio=agenda.color)  # 10:00-11:30

    codigo = await _codigo(reservar(session, agenda, en(MARTES, "11:15"), telefono=OTRO_TELEFONO))

    assert codigo == CodigoError.HORARIO_OCUPADO


async def test_naive_datetime_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    codigo = await _codigo(reservar(session, agenda, datetime(2030, 3, 5, 10, 0)))

    assert codigo == CodigoError.FECHA_INVALIDA


async def test_professional_must_offer_the_service(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    codigo = await _codigo(
        reservar(
            session, agenda, en(SABADO, "10:00"), profesional=agenda.beto, servicio=agenda.color
        )
    )

    assert codigo == CodigoError.SERVICIO_NO_OFRECIDO


async def test_inactive_professional_cannot_be_booked(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    agenda.ana.activo = False
    await session.flush()

    codigo = await _codigo(reservar(session, agenda, en(MARTES, "10:00")))

    assert codigo == CodigoError.PROFESIONAL_NO_ENCONTRADO


async def test_invalid_phone_or_name_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    assert (
        await _codigo(reservar(session, agenda, en(MARTES, "10:00"), telefono="123"))
        == CodigoError.TELEFONO_INVALIDO
    )
    assert (
        await _codigo(
            crear_reserva(
                session,
                negocio_id=agenda.negocio.id,
                servicio_id=agenda.corte.id,
                profesional_id=agenda.ana.id,
                cliente_nombre=" ",
                cliente_telefono=TELEFONO,
                inicio=en(MARTES, "10:00"),
                origen=Origen.AGENTE,
                ahora=AHORA,
            )
        )
        == CodigoError.NOMBRE_INVALIDO
    )


async def test_rejected_booking_leaves_nothing_behind(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    await _codigo(reservar(session, agenda, en(DOMINGO, "11:00")))

    reservas = await session.scalar(
        select(func.count()).select_from(Reserva).where(Reserva.negocio_id == agenda.negocio.id)
    )
    clientes = await session.scalar(
        select(func.count()).select_from(Cliente).where(Cliente.negocio_id == agenda.negocio.id)
    )
    assert (reservas, clientes) == (0, 0)


async def test_third_future_booking_needs_approval(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"))

    with pytest.raises(RequiereAprobacion) as senal:
        await reservar(session, agenda, en(MARTES, "12:00"))

    assert senal.value.tipo == "crear_reserva"
    assert senal.value.parametros["cliente_telefono"] == TELEFONO
    assert senal.value.parametros["profesional_id"] == agenda.ana.id


async def test_past_bookings_do_not_count_toward_the_limit(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"))
    despues = en(MARTES, "11:45")  # both bookings are now in the past

    await reservar(session, agenda, en(MARTES, "12:00"), ahora=despues)


# --- cancelar_reserva --------------------------------------------------------------------


async def test_cancel_with_more_than_24h_notice(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    cancelada = await cancelar_reserva(
        session, negocio_id=agenda.negocio.id, reserva_id=reserva.id, telefono=TELEFONO, ahora=AHORA
    )

    assert cancelada.estado == EstadoReserva.CANCELADA
    assert cancelada.cancelada_en == AHORA


async def test_cancel_with_exactly_24h_notice_is_direct(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    await cancelar_reserva(
        session,
        negocio_id=agenda.negocio.id,
        reserva_id=reserva.id,
        telefono=TELEFONO,
        ahora=en(LUNES, "10:00"),
    )


async def test_cancel_with_less_than_24h_notice_needs_approval(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    with pytest.raises(RequiereAprobacion) as senal:
        await cancelar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            ahora=en(LUNES, "10:01"),
        )

    assert senal.value.tipo == "cancelar_reserva"
    assert reserva.estado == EstadoReserva.CONFIRMADA  # nothing changed


async def test_cancel_with_wrong_phone_looks_like_not_found(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    codigo = await _codigo(
        cancelar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=OTRO_TELEFONO,
            ahora=AHORA,
        )
    )

    assert codigo == CodigoError.RESERVA_NO_ENCONTRADA


async def test_cancel_twice_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    def cancelar() -> Awaitable[Reserva]:
        return cancelar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            ahora=AHORA,
        )

    await cancelar()
    codigo = await _codigo(cancelar())

    assert codigo == CodigoError.RESERVA_NO_ACTIVA


async def test_cannot_cancel_a_booking_that_already_started(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    codigo = await _codigo(
        cancelar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            ahora=en(MARTES, "10:10"),
            forzar=True,
        )
    )

    assert codigo == CodigoError.EN_EL_PASADO


# --- reprogramar_reserva -----------------------------------------------------------------


async def test_reschedule_moves_the_booking(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    movida = await reprogramar_reserva(
        session,
        negocio_id=agenda.negocio.id,
        reserva_id=reserva.id,
        telefono=TELEFONO,
        nuevo_inicio=en(MARTES, "16:00"),
        ahora=AHORA,
    )

    assert a_local(movida.inicio) == en(MARTES, "16:00")
    assert movida.fin - movida.inicio == timedelta(minutes=30)


async def test_reschedule_may_overlap_its_own_old_slot(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    await reprogramar_reserva(
        session,
        negocio_id=agenda.negocio.id,
        reserva_id=reserva.id,
        telefono=TELEFONO,
        nuevo_inicio=en(MARTES, "10:15"),
        ahora=AHORA,
    )


async def test_reschedule_to_another_professional(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    movida = await reprogramar_reserva(
        session,
        negocio_id=agenda.negocio.id,
        reserva_id=reserva.id,
        telefono=TELEFONO,
        nuevo_inicio=en(SABADO, "11:00"),
        profesional_id=agenda.beto.id,
        ahora=AHORA,
    )

    assert movida.profesional_id == agenda.beto.id


async def test_reschedule_into_an_occupied_slot_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "16:00"), telefono=OTRO_TELEFONO)

    codigo = await _codigo(
        reprogramar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            nuevo_inicio=en(MARTES, "16:15"),
            ahora=AHORA,
        )
    )

    assert codigo == CodigoError.HORARIO_OCUPADO
    assert a_local(reserva.inicio) == en(MARTES, "10:00")


async def test_reschedule_outside_hours_is_rejected(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))

    codigo = await _codigo(
        reprogramar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            nuevo_inicio=en(DOMINGO, "10:00"),
            ahora=AHORA,
        )
    )

    assert codigo == CodigoError.FUERA_DE_HORARIO


async def test_reschedule_with_less_than_24h_notice_needs_approval(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(LUNES, "15:00"))

    with pytest.raises(RequiereAprobacion) as senal:
        await reprogramar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            nuevo_inicio=en(MARTES, "15:00"),
            ahora=AHORA,
        )

    assert senal.value.tipo == "reprogramar_reserva"


# --- buscar_reservas_cliente -------------------------------------------------------------


async def test_customer_only_sees_own_upcoming_confirmed_bookings(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    propia = await reservar(session, agenda, en(MARTES, "10:00"))
    cancelada = await reservar(session, agenda, en(MARTES, "11:00"))
    await cancelar_reserva(
        session,
        negocio_id=agenda.negocio.id,
        reserva_id=cancelada.id,
        telefono=TELEFONO,
        ahora=AHORA,
    )
    await reservar(session, agenda, en(MARTES, "12:00"), telefono=OTRO_TELEFONO)

    reservas = await buscar_reservas_cliente(
        session, negocio_id=agenda.negocio.id, telefono="9 0000 0010", ahora=AHORA
    )

    assert [r.id for r in reservas] == [propia.id]
    assert reservas[0].servicio.nombre == "Corte"


async def test_bookings_are_scoped_to_the_business(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    otra = await crear_agenda(session)
    await reservar(session, otra, en(MARTES, "10:00"))

    assert (
        await buscar_reservas_cliente(
            session, negocio_id=agenda.negocio.id, telefono=TELEFONO, ahora=AHORA
        )
        == []
    )
