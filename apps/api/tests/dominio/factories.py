"""A small, fully known test business. Tests depend on these exact values, so keep them stable.

Reference week: Monday 4 March 2030 (Chile is on summer time, UTC-3).

- Ana:  Monday-Friday 10:00-14:00 and 15:00-19:00. Does "Corte" (30 min) and "Color" (90 min).
- Beto: Saturday 10:00-14:00. Does only "Corte".
- "Inactivo": an inactive service, must never be bookable.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.reservas import crear_reserva
from horalista.dominio.tiempo import local
from horalista.models import Horario, Negocio, Origen, Profesional, Reserva, Servicio

LUNES = date(2030, 3, 4)
MARTES = date(2030, 3, 5)
SABADO = date(2030, 3, 9)
DOMINGO = date(2030, 3, 10)
AHORA = local(LUNES, time(9, 0))  # Monday 09:00, before Ana starts

TELEFONO = "+56900000010"
OTRO_TELEFONO = "+56900000020"


@dataclass
class Agenda:
    negocio: Negocio
    corte: Servicio
    color: Servicio
    inactivo: Servicio
    ana: Profesional
    beto: Profesional


def en(dia: date, hhmm: str) -> datetime:
    horas, minutos = hhmm.split(":")
    return local(dia, time(int(horas), int(minutos)))


async def crear_agenda(session: AsyncSession) -> Agenda:
    negocio = Negocio(
        slug=f"test-{uuid4().hex[:8]}",
        nombre="Peluquería Test",
        rubro="peluquería",
        direccion="Calle Falsa 123",
        comuna="Santiago",
        telefono="+56900000999",
    )
    corte = Servicio(
        negocio=negocio,
        nombre="Corte",
        descripcion="Corte de pelo",
        duracion_min=30,
        precio_clp=10000,
    )
    color = Servicio(
        negocio=negocio,
        nombre="Color",
        descripcion="Tintura completa",
        duracion_min=90,
        precio_clp=40000,
    )
    inactivo = Servicio(
        negocio=negocio,
        nombre="Alisado",
        descripcion="Ya no se ofrece",
        duracion_min=60,
        precio_clp=1,
        activo=False,
    )
    semana = [
        Horario(dia_semana=d, hora_inicio=time(h0), hora_fin=time(h1))
        for d in range(5)
        for h0, h1 in ((10, 14), (15, 19))
    ]
    ana = Profesional(
        negocio=negocio, nombre="Ana", servicios=[corte, color, inactivo], horarios=semana
    )
    beto = Profesional(
        negocio=negocio,
        nombre="Beto",
        servicios=[corte],
        horarios=[Horario(dia_semana=5, hora_inicio=time(10), hora_fin=time(14))],
    )
    session.add_all([negocio, corte, color, inactivo, ana, beto])
    await session.flush()
    return Agenda(negocio, corte, color, inactivo, ana, beto)


async def reservar(
    session: AsyncSession,
    agenda: Agenda,
    inicio: datetime,
    *,
    profesional: Profesional | None = None,
    servicio: Servicio | None = None,
    telefono: str = TELEFONO,
    ahora: datetime = AHORA,
) -> Reserva:
    return await crear_reserva(
        session,
        negocio_id=agenda.negocio.id,
        servicio_id=(servicio or agenda.corte).id,
        profesional_id=(profesional or agenda.ana).id,
        cliente_nombre="Juan Pérez",
        cliente_telefono=telefono,
        inicio=inicio,
        origen=Origen.AGENTE,
        ahora=ahora,
    )
