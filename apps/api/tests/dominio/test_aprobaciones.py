import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.aprobaciones import (
    aprobar_accion,
    listar_pendientes,
    proponer_accion,
    rechazar_accion,
)
from horalista.dominio.errores import CodigoError, ErrorDominio, RequiereAprobacion
from horalista.dominio.reservas import cancelar_reserva, reprogramar_reserva
from horalista.dominio.tiempo import a_local
from horalista.models import AccionPropuesta, EstadoAccion, EstadoReserva, Reserva
from tests.dominio.factories import (
    AHORA,
    LUNES,
    MARTES,
    OTRO_TELEFONO,
    TELEFONO,
    Agenda,
    crear_agenda,
    en,
    reservar,
)

POCO_ANTES = en(LUNES, "10:30")  # less than 24 h before a Tuesday 10:00 booking


async def _propuesta_de_cancelacion(
    session: AsyncSession, agenda: Agenda
) -> tuple[Reserva, AccionPropuesta]:
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    with pytest.raises(RequiereAprobacion) as senal:
        await cancelar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            ahora=POCO_ANTES,
        )
    accion = await proponer_accion(session, senal.value, negocio_id=agenda.negocio.id)
    return reserva, accion


async def test_late_cancellation_becomes_a_pending_proposal(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    reserva, accion = await _propuesta_de_cancelacion(session, agenda)

    assert accion.estado == EstadoAccion.PENDIENTE
    assert "24 h" in accion.motivo
    assert reserva.estado == EstadoReserva.CONFIRMADA
    assert [a.id for a in await listar_pendientes(session, negocio_id=agenda.negocio.id)] == [
        accion.id
    ]


async def test_approving_a_cancellation_runs_it(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva, accion = await _propuesta_de_cancelacion(session, agenda)

    aprobada = await aprobar_accion(
        session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=POCO_ANTES
    )

    assert aprobada.estado == EstadoAccion.APROBADA
    assert aprobada.resultado == {"reserva_id": reserva.id, "estado_reserva": "cancelada"}
    assert reserva.estado == EstadoReserva.CANCELADA


async def test_rejecting_leaves_the_booking_untouched(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva, accion = await _propuesta_de_cancelacion(session, agenda)

    rechazada = await rechazar_accion(
        session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=POCO_ANTES
    )

    assert rechazada.estado == EstadoAccion.RECHAZADA
    assert reserva.estado == EstadoReserva.CONFIRMADA


async def test_a_resolved_proposal_cannot_be_resolved_again(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    _, accion = await _propuesta_de_cancelacion(session, agenda)
    await rechazar_accion(
        session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=POCO_ANTES
    )

    with pytest.raises(ErrorDominio) as error:
        await aprobar_accion(
            session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=POCO_ANTES
        )
    assert error.value.codigo == CodigoError.ACCION_NO_PENDIENTE


async def test_proposals_are_scoped_to_their_business(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    otra = await crear_agenda(session)
    _, accion = await _propuesta_de_cancelacion(session, agenda)

    with pytest.raises(ErrorDominio) as error:
        await aprobar_accion(session, negocio_id=otra.negocio.id, accion_id=accion.id, ahora=AHORA)
    assert error.value.codigo == CodigoError.ACCION_NO_ENCONTRADA


async def test_approved_extra_booking_is_created(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"))
    with pytest.raises(RequiereAprobacion) as senal:
        await reservar(session, agenda, en(MARTES, "12:00"))
    accion = await proponer_accion(session, senal.value, negocio_id=agenda.negocio.id)

    aprobada = await aprobar_accion(
        session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=AHORA
    )

    assert aprobada.resultado is not None
    nueva = await session.get(Reserva, aprobada.resultado["reserva_id"])
    assert nueva is not None
    assert a_local(nueva.inicio) == en(MARTES, "12:00")


async def test_approval_rechecks_hard_rules_and_keeps_proposal_pending(
    session: AsyncSession,
) -> None:
    """The slot was taken by someone else while the proposal waited."""
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"))
    with pytest.raises(RequiereAprobacion) as senal:
        await reservar(session, agenda, en(MARTES, "12:00"))
    accion = await proponer_accion(session, senal.value, negocio_id=agenda.negocio.id)
    await reservar(session, agenda, en(MARTES, "12:00"), telefono=OTRO_TELEFONO)

    with pytest.raises(ErrorDominio) as error:
        await aprobar_accion(
            session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=AHORA
        )

    assert error.value.codigo == CodigoError.HORARIO_OCUPADO
    assert accion.estado == EstadoAccion.PENDIENTE


async def test_approved_late_reschedule_moves_the_booking(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    with pytest.raises(RequiereAprobacion) as senal:
        await reprogramar_reserva(
            session,
            negocio_id=agenda.negocio.id,
            reserva_id=reserva.id,
            telefono=TELEFONO,
            nuevo_inicio=en(MARTES, "16:00"),
            ahora=POCO_ANTES,
        )
    accion = await proponer_accion(session, senal.value, negocio_id=agenda.negocio.id)

    await aprobar_accion(
        session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=POCO_ANTES
    )

    assert a_local(reserva.inicio) == en(MARTES, "16:00")


async def test_unknown_action_type_is_a_programming_error(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    senal = RequiereAprobacion(tipo="borrar_todo", motivo="x", parametros={})
    accion = await proponer_accion(session, senal, negocio_id=agenda.negocio.id)

    with pytest.raises(ValueError, match="desconocido"):
        await aprobar_accion(
            session, negocio_id=agenda.negocio.id, accion_id=accion.id, ahora=AHORA
        )
