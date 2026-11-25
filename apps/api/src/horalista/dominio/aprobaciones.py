"""Human-in-the-loop: sensitive actions are stored as proposals and run only when approved.

Approving re-runs the domain function with `forzar=True`. That skips the soft policy that
triggered the proposal, but every hard rule (schedule, overlap, past) is checked again,
because the agenda may have changed while the proposal was waiting.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.errores import CodigoError, ErrorDominio, RequiereAprobacion
from horalista.dominio.reservas import cancelar_reserva, crear_reserva, reprogramar_reserva
from horalista.models import AccionPropuesta, EstadoAccion, Origen, Reserva


async def proponer_accion(
    session: AsyncSession,
    senal: RequiereAprobacion,
    *,
    negocio_id: int,
    conversacion_id: UUID | None = None,
) -> AccionPropuesta:
    accion = AccionPropuesta(
        negocio_id=negocio_id,
        conversacion_id=conversacion_id,
        tipo=senal.tipo,
        parametros=senal.parametros,
        motivo=senal.motivo,
        estado=EstadoAccion.PENDIENTE,
    )
    session.add(accion)
    await session.flush()
    return accion


async def listar_pendientes(session: AsyncSession, *, negocio_id: int) -> list[AccionPropuesta]:
    return list(
        await session.scalars(
            select(AccionPropuesta)
            .where(
                AccionPropuesta.negocio_id == negocio_id,
                AccionPropuesta.estado == EstadoAccion.PENDIENTE,
            )
            .order_by(AccionPropuesta.created_at)
        )
    )


async def aprobar_accion(
    session: AsyncSession, *, negocio_id: int, accion_id: int, ahora: datetime
) -> AccionPropuesta:
    """Run the proposed action. If a hard rule now fails, ErrorDominio propagates and the
    proposal stays pending so the administrator can see why and reject it."""
    accion = await _obtener_pendiente(session, negocio_id, accion_id)
    reserva = await _ejecutar(session, accion, ahora)
    accion.estado = EstadoAccion.APROBADA
    accion.resultado = {"reserva_id": reserva.id, "estado_reserva": reserva.estado.value}
    accion.resuelta_en = ahora
    await session.flush()
    return accion


async def rechazar_accion(
    session: AsyncSession, *, negocio_id: int, accion_id: int, ahora: datetime
) -> AccionPropuesta:
    accion = await _obtener_pendiente(session, negocio_id, accion_id)
    accion.estado = EstadoAccion.RECHAZADA
    accion.resuelta_en = ahora
    await session.flush()
    return accion


async def _ejecutar(session: AsyncSession, accion: AccionPropuesta, ahora: datetime) -> Reserva:
    p = accion.parametros
    match accion.tipo:
        case "crear_reserva":
            return await crear_reserva(
                session,
                negocio_id=accion.negocio_id,
                servicio_id=_entero(p, "servicio_id"),
                profesional_id=_entero(p, "profesional_id"),
                cliente_nombre=_texto(p, "cliente_nombre"),
                cliente_telefono=_texto(p, "cliente_telefono"),
                inicio=datetime.fromisoformat(_texto(p, "inicio")),
                origen=Origen(_texto(p, "origen")),
                ahora=ahora,
                forzar=True,
            )
        case "cancelar_reserva":
            return await cancelar_reserva(
                session,
                negocio_id=accion.negocio_id,
                reserva_id=_entero(p, "reserva_id"),
                telefono=_texto(p, "telefono"),
                ahora=ahora,
                forzar=True,
            )
        case "reprogramar_reserva":
            profesional_id = p.get("profesional_id")
            return await reprogramar_reserva(
                session,
                negocio_id=accion.negocio_id,
                reserva_id=_entero(p, "reserva_id"),
                telefono=_texto(p, "telefono"),
                nuevo_inicio=datetime.fromisoformat(_texto(p, "nuevo_inicio")),
                profesional_id=int(profesional_id) if profesional_id is not None else None,
                ahora=ahora,
                forzar=True,
            )
        case _:
            raise ValueError(f"Tipo de acción desconocido: {accion.tipo}")


async def _obtener_pendiente(
    session: AsyncSession, negocio_id: int, accion_id: int
) -> AccionPropuesta:
    accion = await session.scalar(
        select(AccionPropuesta).where(
            AccionPropuesta.id == accion_id, AccionPropuesta.negocio_id == negocio_id
        )
    )
    if accion is None:
        raise ErrorDominio(CodigoError.ACCION_NO_ENCONTRADA, "La acción propuesta no existe.")
    if accion.estado != EstadoAccion.PENDIENTE:
        raise ErrorDominio(
            CodigoError.ACCION_NO_PENDIENTE, f"La acción ya fue {accion.estado.value}."
        )
    return accion


def _entero(parametros: dict[str, Any], clave: str) -> int:
    return int(parametros[clave])


def _texto(parametros: dict[str, Any], clave: str) -> str:
    return str(parametros[clave])
