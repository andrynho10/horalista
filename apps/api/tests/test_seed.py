from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import TIMEZONE
from horalista.models import Negocio, Profesional, Reserva
from horalista.seed.run import lunes_proxima_semana, sembrar

HOY = date(2026, 11, 25)  # a Wednesday


def test_demo_bookings_go_to_next_monday() -> None:
    assert lunes_proxima_semana(HOY) == date(2026, 11, 30)
    assert lunes_proxima_semana(date(2026, 11, 30)) == date(2026, 12, 7)  # Monday -> next one


async def test_seed_creates_both_demo_businesses(session: AsyncSession) -> None:
    await sembrar(session, HOY)

    slugs = set(await session.scalars(select(Negocio.slug)))
    assert {"barberia-don-pepe", "kine-andes"} <= slugs


async def test_seed_is_idempotent(session: AsyncSession) -> None:
    await sembrar(session, HOY)
    await sembrar(session, HOY)

    total = await session.scalar(select(func.count()).select_from(Negocio))
    assert total == 2


async def test_seeded_bookings_use_santiago_local_time(session: AsyncSession) -> None:
    await sembrar(session, HOY)

    camila = await session.scalar(select(Profesional).where(Profesional.nombre == "Camila Reyes"))
    assert camila is not None
    reservas = (
        await session.scalars(
            select(Reserva).where(Reserva.profesional_id == camila.id).order_by(Reserva.inicio)
        )
    ).all()
    primera_local = reservas[0].inicio.astimezone(TIMEZONE)
    assert (primera_local.date(), primera_local.hour) == (date(2026, 12, 1), 11)  # Tuesday 11:00
