"""Free-slot calculation.

Split in two on purpose:
- pure functions (`tramos_del_dia`, `inicios_libres`) that only do date maths: fast,
  exhaustive unit tests, no database;
- `consultar_disponibilidad`, which loads schedules and bookings and calls the pure part.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.catalogo import (
    listar_profesionales,
    obtener_profesional_para,
    obtener_servicio,
)
from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.dominio.tiempo import a_local, a_utc, local
from horalista.models import EstadoReserva, Profesional, Reserva

PASO_MINUTOS = 15
MAX_DIAS_CONSULTA = 14


class HorarioSemanal(Protocol):
    """Anything with a weekday and a local time range (the ORM `Horario` fits)."""

    dia_semana: int
    hora_inicio: time
    hora_fin: time


@dataclass(frozen=True)
class Intervalo:
    """Half-open time range [inicio, fin), always in UTC."""

    inicio: datetime
    fin: datetime

    def se_solapa(self, otro: "Intervalo") -> bool:
        return self.inicio < otro.fin and otro.inicio < self.fin

    def contiene(self, otro: "Intervalo") -> bool:
        return self.inicio <= otro.inicio and otro.fin <= self.fin


@dataclass(frozen=True)
class BloqueLibre:
    profesional_id: int
    profesional_nombre: str
    inicio: datetime  # local time (America/Santiago), ready to show
    fin: datetime


def tramos_del_dia(horarios: Iterable[HorarioSemanal], dia: date) -> list[Intervalo]:
    """Working blocks of one date, converted from local wall-clock to UTC.

    Converting per date (not once per weekday) is what makes daylight saving work: 10:00 in
    Santiago is 13:00 UTC in March but 14:00 UTC after the April change.
    """
    tramos = [
        Intervalo(a_utc(local(dia, h.hora_inicio)), a_utc(local(dia, h.hora_fin)))
        for h in horarios
        if h.dia_semana == dia.weekday()
    ]
    return sorted(tramos, key=lambda t: t.inicio)


def inicios_libres(
    tramos: Sequence[Intervalo],
    ocupados: Sequence[Intervalo],
    duracion_min: int,
    ahora: datetime,
    paso_min: int = PASO_MINUTOS,
) -> list[Intervalo]:
    """Every slot of `duracion_min` that fits fully inside a working block, starts after
    `ahora` and does not overlap an existing booking."""
    duracion = timedelta(minutes=duracion_min)
    paso = timedelta(minutes=paso_min)
    libres: list[Intervalo] = []
    for tramo in tramos:
        inicio = tramo.inicio
        while inicio + duracion <= tramo.fin:
            candidato = Intervalo(inicio, inicio + duracion)
            if inicio > ahora and not any(candidato.se_solapa(o) for o in ocupados):
                libres.append(candidato)
            inicio += paso
    return libres


def _dias(desde: date, hasta: date) -> list[date]:
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)]


def validar_rango(desde: date, hasta: date) -> None:
    if hasta < desde:
        raise ErrorDominio(
            CodigoError.RANGO_INVALIDO, "La fecha final no puede ser anterior a la inicial."
        )
    if (hasta - desde).days + 1 > MAX_DIAS_CONSULTA:
        raise ErrorDominio(
            CodigoError.RANGO_INVALIDO,
            f"Consulta como máximo {MAX_DIAS_CONSULTA} días a la vez.",
        )


async def reservas_confirmadas(
    session: AsyncSession, profesional_ids: Sequence[int], ventana: Intervalo
) -> dict[int, list[Intervalo]]:
    """Confirmed bookings overlapping `ventana`, grouped by professional."""
    filas = await session.execute(
        select(Reserva.profesional_id, Reserva.inicio, Reserva.fin).where(
            Reserva.profesional_id.in_(profesional_ids),
            Reserva.estado == EstadoReserva.CONFIRMADA,
            Reserva.inicio < ventana.fin,
            Reserva.fin > ventana.inicio,
        )
    )
    ocupados: dict[int, list[Intervalo]] = defaultdict(list)
    for profesional_id, inicio, fin in filas:
        ocupados[profesional_id].append(Intervalo(a_utc(inicio), a_utc(fin)))
    return ocupados


async def consultar_disponibilidad(
    session: AsyncSession,
    *,
    negocio_id: int,
    servicio_id: int,
    desde: date,
    hasta: date,
    ahora: datetime,
    profesional_id: int | None = None,
) -> list[BloqueLibre]:
    """Real free slots for a service, sorted by time, across one or all professionals."""
    validar_rango(desde, hasta)
    servicio = await obtener_servicio(session, negocio_id, servicio_id)
    profesionales: list[Profesional]
    if profesional_id is not None:
        profesionales = [
            await obtener_profesional_para(session, negocio_id, profesional_id, servicio)
        ]
    else:
        profesionales = await listar_profesionales(
            session, negocio_id=negocio_id, servicio_id=servicio.id
        )
    if not profesionales:
        return []

    ventana = Intervalo(
        a_utc(local(desde, time(0))), a_utc(local(hasta + timedelta(days=1), time(0)))
    )
    ocupados = await reservas_confirmadas(session, [p.id for p in profesionales], ventana)

    bloques = [
        BloqueLibre(p.id, p.nombre, a_local(libre.inicio), a_local(libre.fin))
        for dia in _dias(desde, hasta)
        for p in profesionales
        for libre in inicios_libres(
            tramos_del_dia(p.horarios, dia), ocupados[p.id], servicio.duracion_min, ahora
        )
    ]
    return sorted(bloques, key=lambda b: (b.inicio, b.profesional_nombre))
