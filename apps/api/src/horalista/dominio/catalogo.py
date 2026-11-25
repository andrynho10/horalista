"""Read-only access to the business catalogue: businesses, services and professionals.

All lookups are scoped by `negocio_id`: an id from another business is treated as missing.
"""

import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.models import Negocio, Profesional, Servicio, profesional_servicio


def _normalizar(texto: str) -> str:
    """Lowercase without accents: 'Niño' -> 'nino'."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sin_tildes.lower()


async def obtener_negocio(session: AsyncSession, negocio_id: int) -> Negocio:
    negocio = await session.get(Negocio, negocio_id)
    if negocio is None:
        raise ErrorDominio(CodigoError.NEGOCIO_NO_ENCONTRADO, "El negocio no existe.")
    return negocio


async def obtener_negocio_por_slug(session: AsyncSession, slug: str) -> Negocio:
    negocio = await session.scalar(select(Negocio).where(Negocio.slug == slug))
    if negocio is None:
        raise ErrorDominio(CodigoError.NEGOCIO_NO_ENCONTRADO, f"El negocio '{slug}' no existe.")
    return negocio


async def buscar_servicios(
    session: AsyncSession, *, negocio_id: int, consulta: str | None = None
) -> list[Servicio]:
    """Active services, optionally filtered by words in the name or description.

    Catalogues are small (a handful of services), so filtering in Python keeps this simple
    and accent-insensitive without database extensions.
    """
    servicios = list(
        await session.scalars(
            select(Servicio)
            .where(Servicio.negocio_id == negocio_id, Servicio.activo)
            .order_by(Servicio.nombre)
        )
    )
    if not consulta:
        return servicios
    palabras = [p for p in _normalizar(consulta).split() if len(p) >= 3]
    if not palabras:
        return servicios
    return [
        s
        for s in servicios
        if any(p in _normalizar(f"{s.nombre} {s.descripcion}") for p in palabras)
    ]


async def obtener_servicio(session: AsyncSession, negocio_id: int, servicio_id: int) -> Servicio:
    servicio = await session.scalar(
        select(Servicio).where(
            Servicio.id == servicio_id, Servicio.negocio_id == negocio_id, Servicio.activo
        )
    )
    if servicio is None:
        raise ErrorDominio(
            CodigoError.SERVICIO_NO_ENCONTRADO,
            f"No existe un servicio activo con id {servicio_id} en este negocio.",
        )
    return servicio


async def listar_profesionales(
    session: AsyncSession, *, negocio_id: int, servicio_id: int | None = None
) -> list[Profesional]:
    """Active professionals, optionally only those who perform a given service."""
    consulta = (
        select(Profesional)
        .options(selectinload(Profesional.servicios), selectinload(Profesional.horarios))
        .where(Profesional.negocio_id == negocio_id, Profesional.activo)
        .order_by(Profesional.nombre)
    )
    if servicio_id is not None:
        consulta = consulta.join(
            profesional_servicio, profesional_servicio.c.profesional_id == Profesional.id
        ).where(profesional_servicio.c.servicio_id == servicio_id)
    return list(await session.scalars(consulta))


async def obtener_profesional_para(
    session: AsyncSession, negocio_id: int, profesional_id: int, servicio: Servicio
) -> Profesional:
    """The professional, with schedules loaded, checked to perform `servicio`."""
    profesional = await session.scalar(
        select(Profesional)
        .options(selectinload(Profesional.servicios), selectinload(Profesional.horarios))
        .where(
            Profesional.id == profesional_id,
            Profesional.negocio_id == negocio_id,
            Profesional.activo,
        )
    )
    if profesional is None:
        raise ErrorDominio(
            CodigoError.PROFESIONAL_NO_ENCONTRADO,
            f"No existe un profesional activo con id {profesional_id} en este negocio.",
        )
    if servicio.id not in {s.id for s in profesional.servicios}:
        raise ErrorDominio(
            CodigoError.SERVICIO_NO_OFRECIDO,
            f"{profesional.nombre} no realiza el servicio '{servicio.nombre}'.",
        )
    return profesional
