"""Run one tool call safely. This is the only door from the model to the database.

Order of checks for every call:
1. the tool exists;
2. the arguments match its schema (Pydantic);
3. the phone number matches the one bound to the conversation;
4. sensitive tools on proposal-only channels (MCP) are dry-run, then become a proposal;
5. confirmable tools: first call returns a summary (dry run), second call needs the customer's
   reply in between (outside a chat, only confirmado=true);
6. the tool runs inside a savepoint: if anything fails, its changes are undone.

It never raises: every outcome becomes an `Ejecucion` the model can read and react to.
"""

import json
import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from pydantic import ValidationError
from sqlalchemy import inspect

from horalista.dominio.aprobaciones import proponer_accion
from horalista.dominio.errores import ErrorDominio, RequiereAprobacion
from horalista.dominio.telefono import normalizar_telefono
from horalista.herramientas.base import (
    BloqueoGuardrail,
    Contexto,
    Entrada,
    EntradaConfirmable,
    Herramienta,
    Riesgo,
)
from horalista.herramientas.catalogo import REGISTRO
from horalista.models import ResultadoHerramienta

logger = logging.getLogger(__name__)

R = ResultadoHerramienta
_ERRORES = {R.ERROR_VALIDACION, R.BLOQUEADA, R.ERROR_INTERNO}

INSTRUCCION_CONFIRMAR = (
    "Muestra este resumen al cliente y pregúntale si confirma. Solo si responde que sí, vuelve a "
    "llamar a esta herramienta con exactamente los mismos datos y confirmado=true."
)


@dataclass(frozen=True)
class Ejecucion:
    resultado: ResultadoHerramienta
    salida: dict[str, Any]
    latencia_ms: int

    @property
    def es_error(self) -> bool:
        return self.resultado in _ERRORES

    @property
    def bloqueada(self) -> bool:
        return self.resultado == R.BLOQUEADA

    def como_texto(self) -> str:
        return json.dumps(self.salida, ensure_ascii=False)


async def ejecutar_herramienta(
    ctx: Contexto,
    nombre: str,
    argumentos: dict[str, Any],
    registro: dict[str, Herramienta[Any, Any]] = REGISTRO,
) -> Ejecucion:
    inicio = perf_counter()
    resultado, salida = await _ejecutar(ctx, nombre, argumentos, registro)
    return Ejecucion(resultado, salida, round((perf_counter() - inicio) * 1000))


async def _ejecutar(
    ctx: Contexto,
    nombre: str,
    argumentos: dict[str, Any],
    registro: dict[str, Herramienta[Any, Any]],
) -> tuple[ResultadoHerramienta, dict[str, Any]]:
    herramienta = registro.get(nombre)
    if herramienta is None:
        disponibles = ", ".join(sorted(registro))
        return R.ERROR_VALIDACION, _error(
            "herramienta_desconocida", f"No existe '{nombre}'. Disponibles: {disponibles}."
        )
    try:
        entrada = herramienta.entrada.model_validate(argumentos)
    except ValidationError as error:
        return R.ERROR_VALIDACION, _error("argumentos_invalidos", _describir(error))

    try:
        _vincular_telefono(ctx, herramienta, entrada)
        if herramienta.riesgo is Riesgo.SENSITIVE and ctx.solo_propuestas_sensibles:
            if herramienta.como_propuesta is None:
                raise BloqueoGuardrail("no_disponible", f"'{nombre}' no está disponible aquí.")
            # Dry run first: a wrong id or phone is refused now, instead of becoming a proposal
            # that a person has to read and reject later.
            await _ensayar(ctx, herramienta, entrada)
            return await _proponer(ctx, herramienta.como_propuesta(ctx, entrada))
        if herramienta.requiere_confirmacion:
            resumen = await _gestionar_confirmacion(ctx, herramienta, entrada)
            if resumen is not None:
                return R.REQUIERE_CONFIRMACION, {
                    "estado": "requiere_confirmacion",
                    "resumen": resumen,
                    "instruccion": INSTRUCCION_CONFIRMAR,
                }
        async with ctx.session.begin_nested():
            salida = await herramienta.ejecutar(ctx, entrada)
        return R.OK, salida.model_dump(mode="json")
    except (ErrorDominio, BloqueoGuardrail) as error:
        await _recargar_conversacion(ctx)
        return R.BLOQUEADA, _error(str(error.codigo), error.mensaje)
    except RequiereAprobacion as senal:
        await _recargar_conversacion(ctx)
        return await _proponer(ctx, senal)
    except Exception:
        # A bug, not a rule. Log it with the stack trace; tell the model nothing changed.
        logger.exception("tool_error", extra={"herramienta": nombre})
        await _recargar_conversacion(ctx)
        return R.ERROR_INTERNO, _error(
            "error_interno",
            "Ocurrió un error interno y no se realizó ningún cambio. Ofrece derivar a una persona.",
        )


def _vincular_telefono(ctx: Contexto, herramienta: Herramienta[Any, Any], entrada: Entrada) -> None:
    """The first phone used in a conversation sticks; a different one is refused.

    Done before any savepoint on purpose: the binding must survive a failed tool call.
    """
    conversacion = ctx.conversacion
    if herramienta.campo_telefono is None or conversacion is None:
        return
    telefono = normalizar_telefono(str(getattr(entrada, herramienta.campo_telefono)))
    if conversacion.telefono_cliente is None:
        conversacion.telefono_cliente = telefono
    elif conversacion.telefono_cliente != telefono:
        raise BloqueoGuardrail(
            "telefono_distinto",
            "Por privacidad, en esta conversación solo puedo gestionar el teléfono terminado en "
            f"{conversacion.telefono_cliente[-4:]}. Para otro número, escribe desde ese número.",
        )


async def _gestionar_confirmacion(
    ctx: Contexto, herramienta: Herramienta[Any, Any], entrada: Entrada
) -> str | None:
    """Return a summary to show (first call), or None when the call may run (confirmed)."""
    if not isinstance(entrada, EntradaConfirmable):
        raise TypeError(f"{herramienta.nombre} requiere confirmación pero su entrada no la admite")
    conversacion = ctx.conversacion
    if conversacion is None:
        # Outside the chat (MCP) there is no later customer message to wait for: the MCP client
        # asks its user before each call. The dry run the schema promises still applies.
        return None if entrada.confirmado else await _ensayar(ctx, herramienta, entrada)
    argumentos = entrada.model_dump(mode="json", exclude={"confirmado"})

    if not entrada.confirmado:
        resumen = await _ensayar(ctx, herramienta, entrada)
        conversacion.confirmacion_pendiente = {
            "herramienta": herramienta.nombre,
            "argumentos": argumentos,
            "turno": ctx.turno_numero,
        }
        return resumen

    pendiente = conversacion.confirmacion_pendiente
    if (
        not pendiente
        or pendiente.get("herramienta") != herramienta.nombre
        or pendiente.get("argumentos") != argumentos
    ):
        raise BloqueoGuardrail(
            "confirmacion_requerida",
            f"Antes de ejecutar, llama a {herramienta.nombre} con confirmado=false, muestra el "
            "resumen al cliente y espera su respuesta.",
        )
    if int(pendiente["turno"]) >= ctx.turno_numero:
        raise BloqueoGuardrail(
            "confirmacion_requerida",
            "El cliente todavía no ha respondido al resumen. Muéstraselo y espera su "
            "confirmación en su próximo mensaje.",
        )
    conversacion.confirmacion_pendiente = None
    return None


async def _ensayar(ctx: Contexto, herramienta: Herramienta[Any, Any], entrada: Entrada) -> str:
    """Dry run: execute every domain rule inside a savepoint, then roll it back.

    The customer sees a summary that is already known to be valid (slot free, inside hours).
    Domain errors propagate, so the model learns about a problem before asking for a "yes".
    """
    savepoint = await ctx.session.begin_nested()
    try:
        salida = await herramienta.ejecutar(ctx, entrada)
        return str(getattr(salida, "resumen", salida.model_dump_json()))
    except RequiereAprobacion as senal:
        return (
            f"Esta solicitud no se ejecuta de inmediato: quedará pendiente de aprobación del "
            f"negocio ({senal.motivo})"
        )
    finally:
        await savepoint.rollback()
        await _recargar_conversacion(ctx)


async def _proponer(
    ctx: Contexto, senal: RequiereAprobacion
) -> tuple[ResultadoHerramienta, dict[str, Any]]:
    accion = await proponer_accion(
        ctx.session,
        senal,
        negocio_id=ctx.negocio.id,
        conversacion_id=ctx.conversacion.id if ctx.conversacion else None,
    )
    return R.PROPUESTA, {
        "estado": "pendiente_aprobacion",
        "accion_id": accion.id,
        "motivo": senal.motivo,
        "mensaje": "Quedó registrada y el negocio debe aprobarla. Avisa al cliente que le "
        "confirmarán.",
    }


async def _recargar_conversacion(ctx: Contexto) -> None:
    """After a rolled-back savepoint, SQLAlchemy expires the objects changed inside it. Reading
    an expired attribute triggers implicit IO, which async SQLAlchemy forbids, so reload now."""
    conversacion = ctx.conversacion
    if conversacion is not None and inspect(conversacion).expired_attributes:
        await ctx.session.refresh(conversacion)


def _error(codigo: str, mensaje: str) -> dict[str, Any]:
    return {"error": codigo, "mensaje": mensaje}


def _describir(error: ValidationError) -> str:
    partes = [
        f"{'.'.join(str(p) for p in e['loc']) or 'entrada'}: {e['msg']}"
        for e in error.errors(include_url=False)
    ]
    return "Argumentos inválidos. " + "; ".join(partes)
