"""Booking rules. Every change to the agenda goes through these functions.

Each function validates first and changes the database last, so a rejected request leaves
nothing behind. Functions `flush()` but never `commit()`: the caller owns the transaction.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from horalista.dominio.catalogo import obtener_profesional_para, obtener_servicio
from horalista.dominio.disponibilidad import Intervalo, tramos_del_dia
from horalista.dominio.errores import CodigoError, ErrorDominio, RequiereAprobacion
from horalista.dominio.telefono import normalizar_telefono, validar_nombre
from horalista.dominio.tiempo import (
    DIAS,
    a_local,
    a_utc,
    describir_hora,
    describir_momento,
    exigir_zona_horaria,
    sumar_minutos,
)
from horalista.models import Cliente, EstadoReserva, Origen, Profesional, Reserva

# Business policies. Named constants so a reviewer finds every rule in one place.
ANTICIPACION_MINIMA_CAMBIOS = timedelta(hours=24)  # below this, cancel/reschedule needs a human
HORIZONTE_MAXIMO = timedelta(days=60)  # no bookings further ahead than this
MAX_RESERVAS_FUTURAS_SIN_APROBACION = 2  # a 3rd future booking needs a human


async def crear_reserva(
    session: AsyncSession,
    *,
    negocio_id: int,
    servicio_id: int,
    profesional_id: int,
    cliente_nombre: str,
    cliente_telefono: str,
    inicio: datetime,
    origen: Origen,
    ahora: datetime,
    forzar: bool = False,
) -> Reserva:
    """Create a confirmed booking or raise.

    `forzar=True` is used only after an administrator approved the action: it skips the
    *soft* policy (too many future bookings) but never the hard rules.
    """
    exigir_zona_horaria(inicio, "inicio")
    telefono = normalizar_telefono(cliente_telefono)
    nombre = validar_nombre(cliente_nombre)
    servicio = await obtener_servicio(session, negocio_id, servicio_id)
    profesional = await obtener_profesional_para(session, negocio_id, profesional_id, servicio)
    intervalo = Intervalo(a_utc(inicio), sumar_minutos(inicio, servicio.duracion_min))

    _validar_momento(intervalo.inicio, ahora)
    _validar_dentro_de_horario(profesional, intervalo)
    await _validar_sin_solape(session, profesional, intervalo)

    cliente = await _buscar_cliente(session, negocio_id, telefono)
    if cliente is not None and not forzar:
        await _validar_reservas_futuras(
            session,
            cliente,
            ahora,
            parametros={
                "negocio_id": negocio_id,
                "servicio_id": servicio_id,
                "profesional_id": profesional_id,
                "cliente_nombre": nombre,
                "cliente_telefono": telefono,
                "inicio": a_utc(inicio).isoformat(),
                "origen": origen.value,
            },
        )
    reserva = Reserva(
        negocio_id=negocio_id,
        servicio=servicio,
        profesional=profesional,
        cliente=cliente or Cliente(negocio_id=negocio_id, nombre=nombre, telefono=telefono),
        inicio=intervalo.inicio,
        fin=intervalo.fin,
        estado=EstadoReserva.CONFIRMADA,
        origen=origen,
    )
    async with _guardar_sin_solape(session, profesional, intervalo):
        session.add(reserva)  # cascades to a new Cliente too
    return reserva


async def cancelar_reserva(
    session: AsyncSession,
    *,
    negocio_id: int,
    reserva_id: int,
    telefono: str,
    ahora: datetime,
    forzar: bool = False,
) -> Reserva:
    reserva = await _obtener_reserva_del_cliente(session, negocio_id, reserva_id, telefono)
    _validar_modificable(reserva, ahora)
    if not forzar and reserva.inicio - ahora < ANTICIPACION_MINIMA_CAMBIOS:
        raise RequiereAprobacion(
            tipo="cancelar_reserva",
            motivo=(
                f"Cancelación con menos de 24 h de anticipación "
                f"(reserva del {describir_momento(reserva.inicio)})."
            ),
            parametros={
                "negocio_id": negocio_id,
                "reserva_id": reserva_id,
                "telefono": reserva.cliente.telefono,
            },
        )
    reserva.estado = EstadoReserva.CANCELADA
    reserva.cancelada_en = ahora
    await session.flush()
    return reserva


async def reprogramar_reserva(
    session: AsyncSession,
    *,
    negocio_id: int,
    reserva_id: int,
    telefono: str,
    nuevo_inicio: datetime,
    ahora: datetime,
    profesional_id: int | None = None,
    forzar: bool = False,
) -> Reserva:
    """Move a booking to a new time (and optionally another professional) atomically."""
    exigir_zona_horaria(nuevo_inicio, "nuevo_inicio")
    reserva = await _obtener_reserva_del_cliente(session, negocio_id, reserva_id, telefono)
    _validar_modificable(reserva, ahora)
    if not forzar and reserva.inicio - ahora < ANTICIPACION_MINIMA_CAMBIOS:
        raise RequiereAprobacion(
            tipo="reprogramar_reserva",
            motivo=(
                f"Reprogramación con menos de 24 h de anticipación "
                f"(reserva del {describir_momento(reserva.inicio)})."
            ),
            parametros={
                "negocio_id": negocio_id,
                "reserva_id": reserva_id,
                "telefono": reserva.cliente.telefono,
                "nuevo_inicio": a_utc(nuevo_inicio).isoformat(),
                "profesional_id": profesional_id,
            },
        )

    servicio = await obtener_servicio(session, negocio_id, reserva.servicio_id)
    profesional = await obtener_profesional_para(
        session, negocio_id, profesional_id or reserva.profesional_id, servicio
    )
    intervalo = Intervalo(a_utc(nuevo_inicio), sumar_minutos(nuevo_inicio, servicio.duracion_min))
    _validar_momento(intervalo.inicio, ahora)
    _validar_dentro_de_horario(profesional, intervalo)
    # The booking itself is excluded: moving 10:00 -> 10:15 overlaps only with itself.
    await _validar_sin_solape(session, profesional, intervalo, excluir_id=reserva.id)

    async with _guardar_sin_solape(session, profesional, intervalo):
        reserva.profesional = profesional
        reserva.inicio = intervalo.inicio
        reserva.fin = intervalo.fin
    return reserva


async def buscar_reservas_cliente(
    session: AsyncSession, *, negocio_id: int, telefono: str, ahora: datetime
) -> list[Reserva]:
    """Upcoming confirmed bookings of the customer that owns `telefono`, and nobody else's."""
    telefono_normalizado = normalizar_telefono(telefono)
    return list(
        await session.scalars(
            select(Reserva)
            .join(Cliente, Cliente.id == Reserva.cliente_id)
            .options(
                selectinload(Reserva.servicio),
                selectinload(Reserva.profesional),
                selectinload(Reserva.cliente),
            )
            .where(
                Reserva.negocio_id == negocio_id,
                Cliente.telefono == telefono_normalizado,
                Reserva.estado == EstadoReserva.CONFIRMADA,
                Reserva.inicio > ahora,
            )
            .order_by(Reserva.inicio)
        )
    )


# --- rules -----------------------------------------------------------------------------


def _validar_momento(inicio: datetime, ahora: datetime) -> None:
    if inicio <= ahora:
        raise ErrorDominio(
            CodigoError.EN_EL_PASADO, "Esa hora ya pasó. Elige un horario a partir de ahora."
        )
    if inicio - ahora > HORIZONTE_MAXIMO:
        raise ErrorDominio(
            CodigoError.DEMASIADO_LEJOS,
            f"Solo se puede reservar hasta {HORIZONTE_MAXIMO.days} días hacia adelante.",
        )


def _validar_dentro_de_horario(profesional: Profesional, intervalo: Intervalo) -> None:
    dia = a_local(intervalo.inicio).date()
    tramos = tramos_del_dia(profesional.horarios, dia)
    if any(tramo.contiene(intervalo) for tramo in tramos):
        return
    nombre_dia = DIAS[dia.weekday()]
    if not tramos:
        detalle = f"{profesional.nombre} no atiende los {nombre_dia}."
    else:
        rangos = " y ".join(
            f"de {describir_hora(t.inicio)} a {describir_hora(t.fin)}" for t in tramos
        )
        detalle = f"{profesional.nombre} atiende el {nombre_dia} {rangos}."
    raise ErrorDominio(
        CodigoError.FUERA_DE_HORARIO,
        f"El horario {describir_hora(intervalo.inicio)}-{describir_hora(intervalo.fin)} "
        f"está fuera de la jornada. {detalle}",
    )


async def _validar_sin_solape(
    session: AsyncSession,
    profesional: Profesional,
    intervalo: Intervalo,
    excluir_id: int | None = None,
) -> None:
    """Friendly pre-check. The EXCLUDE constraint is what guarantees it under concurrency."""
    consulta = select(Reserva).where(
        Reserva.profesional_id == profesional.id,
        Reserva.estado == EstadoReserva.CONFIRMADA,
        Reserva.inicio < intervalo.fin,
        Reserva.fin > intervalo.inicio,
    )
    if excluir_id is not None:
        consulta = consulta.where(Reserva.id != excluir_id)
    choque = await session.scalar(consulta.limit(1))
    if choque is not None:
        raise _error_ocupado(profesional, intervalo)


@asynccontextmanager
async def _guardar_sin_solape(
    session: AsyncSession, profesional: Profesional, intervalo: Intervalo
) -> AsyncIterator[None]:
    """Apply the changes made inside the `async with` block in a savepoint and flush them;
    translate the DB's no-overlap violation into a domain error.

    This is the path taken when two requests race for the same slot: both pass the
    pre-check, the database lets only one in. The savepoint keeps the session usable.

    The changes MUST be made inside the block: `begin_nested()` flushes pending changes
    before opening the savepoint, so a change made earlier would hit the database outside
    the savepoint and a violation would abort the whole transaction.
    """
    try:
        async with session.begin_nested():
            yield
            await session.flush()
    except IntegrityError as error:
        if "reserva_sin_solape" in str(error.orig):
            raise _error_ocupado(profesional, intervalo) from error
        raise


def _error_ocupado(profesional: Profesional, intervalo: Intervalo) -> ErrorDominio:
    return ErrorDominio(
        CodigoError.HORARIO_OCUPADO,
        f"{profesional.nombre} ya tiene una reserva que choca con "
        f"{describir_momento(intervalo.inicio)}. Consulta la disponibilidad para ver otras horas.",
    )


def _validar_modificable(reserva: Reserva, ahora: datetime) -> None:
    if reserva.estado != EstadoReserva.CONFIRMADA:
        raise ErrorDominio(CodigoError.RESERVA_NO_ACTIVA, "Esa reserva ya está cancelada.")
    if reserva.inicio <= ahora:
        raise ErrorDominio(
            CodigoError.EN_EL_PASADO, "Esa reserva ya ocurrió o está en curso; no se puede cambiar."
        )


async def _validar_reservas_futuras(
    session: AsyncSession, cliente: Cliente, ahora: datetime, parametros: dict[str, Any]
) -> None:
    futuras = await session.scalar(
        select(func.count())
        .select_from(Reserva)
        .where(
            Reserva.cliente_id == cliente.id,
            Reserva.estado == EstadoReserva.CONFIRMADA,
            Reserva.inicio > ahora,
        )
    )
    if (futuras or 0) >= MAX_RESERVAS_FUTURAS_SIN_APROBACION:
        raise RequiereAprobacion(
            tipo="crear_reserva",
            motivo=f"El cliente ya tiene {futuras} reservas futuras; una más requiere aprobación.",
            parametros=parametros,
        )


async def _buscar_cliente(session: AsyncSession, negocio_id: int, telefono: str) -> Cliente | None:
    return await session.scalar(
        select(Cliente).where(Cliente.negocio_id == negocio_id, Cliente.telefono == telefono)
    )


async def _obtener_reserva_del_cliente(
    session: AsyncSession, negocio_id: int, reserva_id: int, telefono: str
) -> Reserva:
    """The booking only if it belongs to the customer with that phone.

    The error is the same whether the booking does not exist or belongs to someone else, so
    nobody can probe other customers' bookings by guessing ids.
    """
    telefono_normalizado = normalizar_telefono(telefono)
    reserva = await session.scalar(
        select(Reserva)
        .join(Cliente, Cliente.id == Reserva.cliente_id)
        .options(
            selectinload(Reserva.cliente),
            selectinload(Reserva.servicio),
            selectinload(Reserva.profesional),
        )
        .where(
            Reserva.id == reserva_id,
            Reserva.negocio_id == negocio_id,
            Cliente.telefono == telefono_normalizado,
        )
    )
    if reserva is None:
        raise ErrorDominio(
            CodigoError.RESERVA_NO_ENCONTRADA,
            "No encontré una reserva con ese número asociada a ese teléfono.",
        )
    return reserva
