"""The agent loop, written by hand (see docs/adr/0002-agente-sin-framework.md).

One customer message = one turn:

    customer text -> model -> tool calls? -> validate + run each -> results -> model -> ...
                                   no -> final text

Limits: at most `max_pasos` model calls per turn and a total deadline for model calls. The loop
is an async generator: it yields `Evento`s as it goes, so the API can stream progress (SSE).
It flushes but never commits; the caller owns the transaction.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic, perf_counter
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.agente import prompt
from horalista.agente.costos import costo_usd
from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.tipos import ErrorProveedor, Mensaje, Uso
from horalista.conocimiento.embeddings import Embedder
from horalista.herramientas.base import Contexto, Herramienta
from horalista.herramientas.catalogo import REGISTRO
from horalista.herramientas.ejecutor import Ejecucion, ejecutar_herramienta
from horalista.models import (
    Conversacion,
    EstadoConversacion,
    Negocio,
    Origen,
    ResultadoTurno,
    RolMensaje,
    ToolCall,
    TurnoAgente,
)
from horalista.models import Mensaje as MensajeDB

logger = logging.getLogger(__name__)

TipoEvento = Literal[
    "turno_inicio", "pensando", "herramienta_inicio", "herramienta_fin", "mensaje", "fin"
]

# What the customer reads when the turn could not finish normally.
RESPUESTAS_DE_RESPALDO: dict[ResultadoTurno, str] = {
    ResultadoTurno.LIMITE_PASOS: (
        "Me enredé un poco con tu solicitud. Ya le avisé a una persona del equipo para que te "
        "ayude directamente."
    ),
    ResultadoTurno.TIMEOUT: "Me estoy demorando más de la cuenta. ¿Me lo escribes de nuevo?",
    ResultadoTurno.ERROR_PROVEEDOR: (
        "Tuve un problema técnico para responderte. Inténtalo de nuevo en un momento, por favor."
    ),
    ResultadoTurno.RECHAZO_MODELO: (
        "No puedo ayudarte con eso. Si es sobre tus reservas, cuéntame qué necesitas."
    ),
    ResultadoTurno.ESCALADA: (
        "Tu conversación ya está con una persona del equipo; te contactarán pronto por este medio."
    ),
}


@dataclass(frozen=True)
class ConfigAgente:
    max_pasos: int = 6
    timeout_s: float = 90.0  # total time budget for model calls in one turn
    turnos_historial: int = 10  # previous turns sent back to the model as context
    embedder: Embedder | None = None  # FAQ search; None = full-text search


@dataclass(frozen=True)
class Evento:
    tipo: TipoEvento
    datos: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Turno:
    """Mutable state of the turn in progress."""

    nuevos: list[Mensaje]
    uso: Uso = field(default_factory=Uso)
    pasos: int = 0
    modelo: str = ""
    resultado: ResultadoTurno = ResultadoTurno.EN_CURSO
    texto_final: str = ""


async def ejecutar_turno(
    session: AsyncSession,
    proveedor: LLMProvider,
    *,
    conversacion_id: UUID,
    texto: str,
    ahora: datetime,
    config: ConfigAgente | None = None,
    registro: dict[str, Herramienta[Any, Any]] = REGISTRO,
) -> AsyncIterator[Evento]:
    config = config or ConfigAgente()
    inicio = perf_counter()
    conversacion = await _bloquear_conversacion(session, conversacion_id)
    negocio = await session.get_one(Negocio, conversacion.negocio_id)
    historial = await _cargar_historial(session, conversacion_id, config.turnos_historial)
    turno_db = TurnoAgente(
        conversacion_id=conversacion_id,
        numero=await _siguiente_numero(session, conversacion_id),
        proveedor=proveedor.nombre,
        modelo=proveedor.modelo,
        transcript=[],
    )
    session.add(turno_db)
    await session.flush()
    session.add(
        MensajeDB(
            conversacion_id=conversacion_id,
            turno_id=turno_db.id,
            rol=RolMensaje.USUARIO,
            contenido=texto,
        )
    )
    yield Evento("turno_inicio", {"turno": turno_db.numero})

    turno = _Turno(nuevos=[Mensaje(rol="usuario", texto=texto)], modelo=proveedor.modelo)
    if conversacion.estado == EstadoConversacion.ESCALADA:
        turno.resultado = ResultadoTurno.ESCALADA  # a human owns it now: no model call
    else:
        ctx = Contexto(
            session=session,
            negocio=negocio,
            ahora=ahora,
            origen=Origen.AGENTE,
            conversacion=conversacion,
            turno_numero=turno_db.numero,
            embedder=config.embedder,
        )
        async for evento in _pasos(proveedor, ctx, historial, turno, turno_db, config, registro):
            yield evento

    _cerrar_turno(turno, conversacion)
    await _guardar_turno(session, turno_db, turno, conversacion, inicio)
    yield Evento("mensaje", {"texto": turno.texto_final})
    yield Evento("fin", _resumen_turno(turno_db, conversacion))


async def _pasos(
    proveedor: LLMProvider,
    ctx: Contexto,
    historial: list[Mensaje],
    turno: _Turno,
    turno_db: TurnoAgente,
    config: ConfigAgente,
    registro: dict[str, Herramienta[Any, Any]],
) -> AsyncIterator[Evento]:
    """The loop itself: model call -> tools -> model call ... until text, error or limit."""
    sistema = prompt.instrucciones(ctx.negocio)
    contexto = prompt.contexto_temporal(ctx.ahora)
    definiciones = [h.definicion() for h in registro.values()]
    limite = monotonic() + config.timeout_s

    for paso in range(1, config.max_pasos + 1):
        yield Evento("pensando", {"paso": paso})
        try:
            async with asyncio.timeout(max(0.0, limite - monotonic())):
                respuesta = await proveedor.generar(
                    sistema=sistema,
                    contexto=contexto,
                    mensajes=historial + turno.nuevos,
                    herramientas=definiciones,
                )
        except TimeoutError:
            turno.resultado = ResultadoTurno.TIMEOUT
            return
        except ErrorProveedor as error:
            logger.warning("provider_error", extra=_log(ctx, error=str(error)))
            turno.resultado = ResultadoTurno.ERROR_PROVEEDOR
            return

        turno.pasos = paso
        turno.uso += respuesta.uso
        turno.modelo = respuesta.modelo
        turno.nuevos.append(respuesta.mensaje)

        if respuesta.motivo_fin == "rechazo":
            turno.resultado = ResultadoTurno.RECHAZO_MODELO
            return
        if not respuesta.mensaje.llamadas:
            turno.resultado = ResultadoTurno.COMPLETADO
            turno.texto_final = respuesta.mensaje.texto
            return

        # Sequential on purpose: one AsyncSession must not run concurrent queries.
        for llamada in respuesta.mensaje.llamadas:
            yield Evento("herramienta_inicio", {"nombre": llamada.nombre, "paso": paso})
            ejecucion = await ejecutar_herramienta(
                ctx, llamada.nombre, llamada.argumentos, registro
            )
            _registrar_tool_call(ctx, turno_db, paso, llamada.nombre, llamada.argumentos, ejecucion)
            turno.nuevos.append(
                Mensaje(
                    rol="herramienta",
                    llamada_id=llamada.id,
                    texto=ejecucion.como_texto(),
                    es_error=ejecucion.es_error,
                )
            )
            yield Evento(
                "herramienta_fin",
                {
                    "nombre": llamada.nombre,
                    "resultado": ejecucion.resultado.value,
                    "latencia_ms": ejecucion.latencia_ms,
                },
            )

    turno.resultado = ResultadoTurno.LIMITE_PASOS


def _cerrar_turno(turno: _Turno, conversacion: Conversacion) -> None:
    """Pick the customer-facing text and keep the transcript well-formed for the next turn."""
    if turno.resultado == ResultadoTurno.LIMITE_PASOS:
        conversacion.estado = EstadoConversacion.ESCALADA
        conversacion.motivo_escalamiento = "El agente alcanzó el límite de pasos sin resolver."
    if not turno.texto_final:
        turno.texto_final = RESPUESTAS_DE_RESPALDO.get(
            turno.resultado, RESPUESTAS_DE_RESPALDO[ResultadoTurno.ERROR_PROVEEDOR]
        )
        # Next turn's history must end with an assistant message, not a dangling tool result.
        turno.nuevos.append(Mensaje(rol="asistente", texto=turno.texto_final))


async def _guardar_turno(
    session: AsyncSession,
    turno_db: TurnoAgente,
    turno: _Turno,
    conversacion: Conversacion,
    inicio: float,
) -> None:
    turno_db.modelo = turno.modelo
    turno_db.tokens_entrada = turno.uso.tokens_entrada_total
    turno_db.tokens_salida = turno.uso.tokens_salida
    turno_db.costo_usd = costo_usd(turno.modelo, turno.uso)
    turno_db.latencia_ms = round((perf_counter() - inicio) * 1000)
    turno_db.pasos = turno.pasos
    turno_db.resultado = turno.resultado
    turno_db.transcript = [m.model_dump(mode="json") for m in turno.nuevos]
    session.add(
        MensajeDB(
            conversacion_id=conversacion.id,
            turno_id=turno_db.id,
            rol=RolMensaje.ASISTENTE,
            contenido=turno.texto_final,
        )
    )
    await session.flush()
    logger.info(
        "turn_finished",
        extra={
            "conversation_id": str(conversacion.id),
            "turno": turno_db.numero,
            "resultado": turno.resultado.value,
            "pasos": turno.pasos,
            "modelo": turno.modelo,
            "tokens_entrada": turno_db.tokens_entrada,
            "tokens_salida": turno_db.tokens_salida,
            "costo_usd": turno_db.costo_usd,
            "latencia_ms": turno_db.latencia_ms,
        },
    )


def _registrar_tool_call(
    ctx: Contexto,
    turno_db: TurnoAgente,
    paso: int,
    nombre: str,
    argumentos: dict[str, Any],
    ejecucion: Ejecucion,
) -> None:
    assert ctx.conversacion is not None
    ctx.session.add(
        ToolCall(
            conversacion_id=ctx.conversacion.id,
            turno_id=turno_db.id,
            paso=paso,
            nombre=nombre,
            entrada=argumentos,
            salida=ejecucion.salida,
            resultado=ejecucion.resultado,
            error=ejecucion.salida.get("mensaje") if ejecucion.es_error else None,
            bloqueada=ejecucion.bloqueada,
            latencia_ms=ejecucion.latencia_ms,
        )
    )
    logger.info(
        "tool_call",
        extra=_log(
            ctx,
            herramienta=nombre,
            resultado=ejecucion.resultado.value,
            latencia_ms=ejecucion.latencia_ms,
        ),
    )


def _resumen_turno(turno_db: TurnoAgente, conversacion: Conversacion) -> dict[str, Any]:
    return {
        "turno": turno_db.numero,
        "resultado": turno_db.resultado.value,
        "pasos": turno_db.pasos,
        "modelo": turno_db.modelo,
        "tokens_entrada": turno_db.tokens_entrada,
        "tokens_salida": turno_db.tokens_salida,
        "costo_usd": str(turno_db.costo_usd) if turno_db.costo_usd is not None else None,
        "latencia_ms": turno_db.latencia_ms,
        "estado_conversacion": conversacion.estado.value,
    }


async def _bloquear_conversacion(session: AsyncSession, conversacion_id: UUID) -> Conversacion:
    """SELECT ... FOR UPDATE: two messages sent at once to the same conversation are processed
    one after the other, so turn numbers and the pending confirmation never get mixed up."""
    conversacion = await session.scalar(
        select(Conversacion)
        .where(Conversacion.id == conversacion_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if conversacion is None:
        raise LookupError(f"Conversación {conversacion_id} no existe")
    return conversacion


async def _siguiente_numero(session: AsyncSession, conversacion_id: UUID) -> int:
    ultimo = await session.scalar(
        select(func.max(TurnoAgente.numero)).where(TurnoAgente.conversacion_id == conversacion_id)
    )
    return (ultimo or 0) + 1


async def _cargar_historial(
    session: AsyncSession, conversacion_id: UUID, turnos: int
) -> list[Mensaje]:
    transcripts = (
        await session.scalars(
            select(TurnoAgente.transcript)
            .where(TurnoAgente.conversacion_id == conversacion_id)
            .order_by(TurnoAgente.numero.desc())
            .limit(turnos)
        )
    ).all()
    return [Mensaje.model_validate(m) for t in reversed(transcripts) for m in t]


def _log(ctx: Contexto, **campos: Any) -> dict[str, Any]:
    conversacion = str(ctx.conversacion.id) if ctx.conversacion else None
    return {"conversation_id": conversacion, **campos}
