"""Load the demo businesses. Idempotent: existing demo businesses are deleted and recreated.

Run with: uv run python -m horalista.seed.run
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.api.auth import hashear
from horalista.config import TIMEZONE, get_settings
from horalista.conocimiento.embeddings import Embedder, crear_embedder
from horalista.conocimiento.ingesta import ingerir_directorio
from horalista.db import SessionFactory
from horalista.limites import podar
from horalista.models import (
    Administrador,
    Cliente,
    Horario,
    Negocio,
    Origen,
    Profesional,
    Reserva,
    Servicio,
)
from horalista.seed.data import NEGOCIOS_DEMO, NegocioSeed

# One folder of Markdown documents per business slug.
CONOCIMIENTO = Path(__file__).parent / "conocimiento"


def lunes_proxima_semana(hoy: date) -> date:
    """Demo bookings go in next week, so the demo always shows a future agenda."""
    return hoy + timedelta(days=7 - hoy.weekday())


async def sembrar(session: AsyncSession, hoy: date, embedder: Embedder | None = None) -> None:
    slugs = [n.slug for n in NEGOCIOS_DEMO]
    # ON DELETE CASCADE removes everything that belongs to these businesses.
    await session.execute(delete(Negocio).where(Negocio.slug.in_(slugs)))
    for negocio_seed in NEGOCIOS_DEMO:
        negocio = await _sembrar_negocio(session, negocio_seed, lunes_proxima_semana(hoy))
        await ingerir_directorio(
            session,
            negocio_id=negocio.id,
            directorio=CONOCIMIENTO / negocio_seed.slug,
            embedder=embedder,
        )
    await session.commit()


async def _sembrar_negocio(session: AsyncSession, seed: NegocioSeed, lunes: date) -> Negocio:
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
    if seed.admin_usuario:
        session.add(
            Administrador(negocio=negocio, usuario=seed.admin_usuario, password_hash=_hash_demo())
        )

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
    return negocio


@lru_cache
def _hash_demo() -> str:
    # Argon2 is slow on purpose (~50 ms); the evals re-seed for every scenario, so hash once.
    return hashear(get_settings().admin_demo_password.get_secret_value())


async def main() -> None:
    async with SessionFactory() as session:
        await sembrar(session, datetime.now(TIMEZONE).date(), crear_embedder(get_settings()))
        # Runs on every start of the container: also a good moment to drop old usage counters.
        await podar(session, datetime.now(UTC))
        await session.commit()
    print(f"Seeded {len(NEGOCIOS_DEMO)} demo businesses.")


if __name__ == "__main__":
    asyncio.run(main())
