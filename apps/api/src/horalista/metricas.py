"""Business metrics for the admin dashboard, computed in SQL over a time window.

Definitions (also shown in the UI, so the numbers can be explained):
- a conversation counts only if the customer wrote at least once (opening the chat is not one);
- "resuelta sin humano": not escalated and no action left for a human to approve;
- average cost: only over conversations whose every turn has a known price. The ones with an
  unknown price are counted apart, never averaged as 0.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import Select, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.models import (
    AccionPropuesta,
    Conversacion,
    EstadoAccion,
    EstadoConversacion,
    Origen,
    Reserva,
    ToolCall,
    TurnoAgente,
)


@dataclass(frozen=True)
class Metricas:
    desde: datetime
    conversaciones: int
    resueltas_sin_humano: int
    escaladas: int
    reservas_agente: int
    bloqueos_guardrails: int
    acciones_pendientes: int
    turnos: int
    costo_promedio_usd: Decimal | None
    conversaciones_costo_desconocido: int
    latencia_p50_ms: int | None
    latencia_p95_ms: int | None

    @property
    def tasa_resolucion(self) -> float | None:
        return self.resueltas_sin_humano / self.conversaciones if self.conversaciones else None

    @property
    def tasa_escalamiento(self) -> float | None:
        return self.escaladas / self.conversaciones if self.conversaciones else None


def _con_turnos(negocio_id: int, desde: datetime) -> Select[Conversacion]:
    return select(Conversacion).where(
        Conversacion.negocio_id == negocio_id,
        Conversacion.created_at >= desde,
        exists().where(TurnoAgente.conversacion_id == Conversacion.id),
    )


async def calcular_metricas(
    session: AsyncSession, *, negocio_id: int, ahora: datetime, dias: int = 30
) -> Metricas:
    desde = ahora - timedelta(days=dias)
    conversaciones = _con_turnos(negocio_id, desde).subquery()
    total = await session.scalar(select(func.count()).select_from(conversaciones)) or 0
    escaladas = (
        await session.scalar(
            select(func.count())
            .select_from(conversaciones)
            .where(conversaciones.c.estado == EstadoConversacion.ESCALADA)
        )
        or 0
    )
    resueltas = (
        await session.scalar(
            select(func.count())
            .select_from(conversaciones)
            .where(
                conversaciones.c.estado != EstadoConversacion.ESCALADA,
                ~exists().where(AccionPropuesta.conversacion_id == conversaciones.c.id),
            )
        )
        or 0
    )
    reservas_agente = (
        await session.scalar(
            select(func.count()).where(
                Reserva.negocio_id == negocio_id,
                Reserva.origen == Origen.AGENTE,
                Reserva.created_at >= desde,
            )
        )
        or 0
    )
    bloqueos = (
        await session.scalar(
            select(func.count())
            .select_from(ToolCall)
            .join(Conversacion, Conversacion.id == ToolCall.conversacion_id)
            .where(
                Conversacion.negocio_id == negocio_id,
                ToolCall.bloqueada,
                ToolCall.created_at >= desde,
            )
        )
        or 0
    )
    pendientes = (
        await session.scalar(
            select(func.count()).where(
                AccionPropuesta.negocio_id == negocio_id,
                AccionPropuesta.estado == EstadoAccion.PENDIENTE,
            )
        )
        or 0
    )

    turnos = (
        select(TurnoAgente.latencia_ms, TurnoAgente.costo_usd, TurnoAgente.conversacion_id)
        .join(Conversacion, Conversacion.id == TurnoAgente.conversacion_id)
        .where(Conversacion.negocio_id == negocio_id, TurnoAgente.created_at >= desde)
        .subquery()
    )
    n_turnos, p50, p95 = (
        await session.execute(
            select(
                func.count(),
                func.percentile_cont(0.5).within_group(turnos.c.latencia_ms),
                func.percentile_cont(0.95).within_group(turnos.c.latencia_ms),
            ).select_from(turnos)
        )
    ).one()

    # Per conversation: total cost, and whether any turn had an unknown price.
    por_conversacion = (
        select(
            func.sum(turnos.c.costo_usd).label("costo"),
            func.bool_or(turnos.c.costo_usd.is_(None)).label("desconocido"),
        )
        .group_by(turnos.c.conversacion_id)
        .subquery()
    )
    promedio, desconocidas = (
        await session.execute(
            select(
                func.avg(por_conversacion.c.costo).filter(~por_conversacion.c.desconocido),
                func.count().filter(por_conversacion.c.desconocido),
            )
        )
    ).one()

    return Metricas(
        desde=desde,
        conversaciones=total,
        resueltas_sin_humano=resueltas,
        escaladas=escaladas,
        reservas_agente=reservas_agente,
        bloqueos_guardrails=bloqueos,
        acciones_pendientes=pendientes,
        turnos=n_turnos,
        costo_promedio_usd=(
            Decimal(promedio).quantize(Decimal("0.000001")) if promedio is not None else None
        ),
        conversaciones_costo_desconocido=desconocidas,
        latencia_p50_ms=round(p50) if p50 is not None else None,
        latencia_p95_ms=round(p95) if p95 is not None else None,
    )
