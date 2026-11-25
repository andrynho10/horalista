"""Load the demo businesses. Idempotent: existing demo businesses are deleted and recreated.

Run with: uv run python -m horalista.seed.run
"""

import asyncio
from datetime import date, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import TIMEZONE
from horalista.db import SessionFactory
from horalista.models import (
    Cliente,
    Horario,
    Negocio,
    Origen,
    Profesional,
    Reserva,
    Servicio,
)
from horalista.seed.data import NEGOCIOS_DEMO, NegocioSeed


def lunes_proxima_semana(hoy: date) -> date:
    """Demo bookings go in next week, so the demo always shows a future agenda."""
    return hoy + timedelta(days=7 - hoy.weekday())


async def sembrar(session: AsyncSession, hoy: date) -> None:
    slugs = [n.slug for n in NEGOCIOS_DEMO]
    # ON DELETE CASCADE removes everything that belongs to these businesses.
    await session.execute(delete(Negocio).where(Negocio.slug.in_(slugs)))
    for negocio_seed in NEGOCIOS_DEMO:
        await _sembrar_negocio(session, negocio_seed, lunes_proxima_semana(hoy))
    await session.commit()


async def _sembrar_negocio(session: AsyncSession, seed: NegocioSeed, lunes: date) -> None:
    negocio = Negocio(
        slug=seed.slug,
        nombre=seed.nombre,
        rubro=seed.rubro,
        direccion=seed.direccion,
        comuna=seed.comuna,
        telefono=seed.telefono,
    )
    session.add(negocio)

    servicios = {
        s.clave: Servicio(
            negocio=negocio,
            nombre=s.nombre,
            descripcion=s.descripcion,
            duracion_min=s.duracion_min,
            precio_clp=s.precio_clp,
            activo=True,
        )
        for s in seed.servicios
    }
    profesionales: dict[str, Profesional] = {}
    for p in seed.profesionales:
        profesional = Profesional(
            negocio=negocio,
            nombre=p.nombre,
            especialidad=p.especialidad,
            activo=True,
            servicios=[servicios[clave] for clave in p.servicios],
            horarios=[
                Horario(dia_semana=dia, hora_inicio=inicio, hora_fin=fin)
                for dia, tramos in p.horario.items()
                for inicio, fin in tramos
            ],
        )
        profesionales[p.nombre] = profesional
    session.add_all([*servicios.values(), *profesionales.values()])

    clientes = {
        tel: Cliente(negocio=negocio, nombre=nombre, telefono=tel) for nombre, tel in seed.clientes
    }
    session.add_all(clientes.values())

    for r in seed.reservas:
        servicio = servicios[r.servicio]
        inicio = datetime.combine(lunes + timedelta(days=r.dia_semana), r.hora, tzinfo=TIMEZONE)
        session.add(
            Reserva(
                negocio=negocio,
                servicio=servicio,
                profesional=profesionales[r.profesional],
                cliente=clientes[r.cliente_telefono],
                inicio=inicio,
                fin=inicio + timedelta(minutes=servicio.duracion_min),
                origen=Origen.SEED,
            )
        )
    await session.flush()


async def main() -> None:
    async with SessionFactory() as session:
        await sembrar(session, datetime.now(TIMEZONE).date())
    print(f"Seeded {len(NEGOCIOS_DEMO)} demo businesses.")


if __name__ == "__main__":
    asyncio.run(main())
