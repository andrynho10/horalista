"""Claude via the official Anthropic SDK (Messages API, manual tool loop driven by our agent)."""

from typing import Any, cast

import anthropic
from anthropic.types.beta import BetaMessage, BetaMessageParam, BetaToolParam

from horalista.agente.tipos import (
    DefinicionHerramienta,
    ErrorProveedor,
    LlamadaHerramienta,
    Mensaje,
    MotivoFin,
    RespuestaModelo,
    Uso,
)

MODELO_POR_DEFECTO = "claude-opus-5-5"
# Models that accept server-side refusal fallbacks: if a safety classifier declines, the API
# re-runs the same request on a fallback model inside the same call.
MODELOS_CON_FALLBACK = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
BETA_FALLBACK = "server-side-fallback-2026-07-01"

_MOTIVOS: dict[str | None, MotivoFin] = {
    "tool_use": "herramientas",
    "refusal": "rechazo",
    "max_tokens": "limite_tokens",
}


class AnthropicProvider:
    nombre = "anthropic"

    def __init__(
        self,
        *,
        modelo: str = MODELO_POR_DEFECTO,
        esfuerzo: str = "medium",
        api_key: str | None = None,
        cliente: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.modelo = modelo
        self.esfuerzo = esfuerzo
        # Without api_key the SDK resolves credentials itself (env var or `ant auth login`).
        self._cliente = cliente or anthropic.AsyncAnthropic(
            api_key=api_key, timeout=60.0, max_retries=2
        )

    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo:
        extra: dict[str, Any] = {}
        if self.modelo in MODELOS_CON_FALLBACK:
            extra = {"betas": [BETA_FALLBACK], "fallbacks": "default"}
        try:
            respuesta = await self._cliente.beta.messages.create(
                model=self.modelo,
                max_tokens=16000,
                output_config={"effort": cast(Any, self.esfuerzo)},
                system=[
                    # Stable part first and cached (tools + this block form the cached prefix).
                    {"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}},
                    {"type": "text", "text": contexto},
                ],
                tools=a_herramientas_claude(herramientas),
                messages=a_mensajes_claude(mensajes, self.modelo),
                **extra,
            )
        except anthropic.APIStatusError as error:
            raise ErrorProveedor(
                f"Claude respondió {error.status_code}: {error.message}"
            ) from error
        except anthropic.APIConnectionError as error:  # includes timeouts
            raise ErrorProveedor(f"No se pudo conectar con Claude: {error}") from error
        return desde_respuesta_claude(respuesta)


def a_herramientas_claude(herramientas: list[DefinicionHerramienta]) -> list[BetaToolParam]:
    return [
        {"name": h.nombre, "description": h.descripcion, "input_schema": h.esquema}
        for h in herramientas
    ]


def a_mensajes_claude(mensajes: list[Mensaje], modelo: str) -> list[BetaMessageParam]:
    """Translate neutral messages to Claude's format.

    Claude-specific rules handled here:
    - tool results go inside a *user* message, and consecutive results share one message;
    - an assistant message produced by this same model is replayed from `crudo` unchanged,
      because its thinking blocks must be sent back exactly as received.
    """
    salida: list[dict[str, Any]] = []
    for mensaje in mensajes:
        if mensaje.rol == "usuario":
            salida.append({"role": "user", "content": mensaje.texto})
        elif mensaje.rol == "asistente":
            salida.append({"role": "assistant", "content": _contenido_asistente(mensaje, modelo)})
        else:
            resultado = {
                "type": "tool_result",
                "tool_use_id": mensaje.llamada_id,
                "content": mensaje.texto,
                "is_error": mensaje.es_error,
            }
            previo = salida[-1] if salida else None
            if previo and previo["role"] == "user" and isinstance(previo["content"], list):
                previo["content"].append(resultado)
            else:
                salida.append({"role": "user", "content": [resultado]})
    return cast(list[BetaMessageParam], salida)


def _contenido_asistente(mensaje: Mensaje, modelo: str) -> list[dict[str, Any]]:
    crudo = mensaje.crudo
    if crudo and crudo.get("proveedor") == "anthropic" and crudo.get("modelo") == modelo:
        return cast(list[dict[str, Any]], crudo["contenido"])
    bloques: list[dict[str, Any]] = []
    if mensaje.texto:
        bloques.append({"type": "text", "text": mensaje.texto})
    bloques.extend(
        {"type": "tool_use", "id": ll.id, "name": ll.nombre, "input": ll.argumentos}
        for ll in mensaje.llamadas
    )
    return bloques or [{"type": "text", "text": "…"}]


def desde_respuesta_claude(respuesta: BetaMessage) -> RespuestaModelo:
    textos: list[str] = []
    llamadas: list[LlamadaHerramienta] = []
    for bloque in respuesta.content:
        if bloque.type == "text":
            textos.append(bloque.text)
        elif bloque.type == "tool_use":
            llamadas.append(
                LlamadaHerramienta(id=bloque.id, nombre=bloque.name, argumentos=dict(bloque.input))
            )
    uso = respuesta.usage
    return RespuestaModelo(
        mensaje=Mensaje(
            rol="asistente",
            texto="".join(textos),
            llamadas=llamadas,
            crudo={
                "proveedor": "anthropic",
                "modelo": respuesta.model,
                "contenido": [bloque.model_dump(mode="json") for bloque in respuesta.content],
            },
        ),
        uso=Uso(
            tokens_entrada=uso.input_tokens,
            tokens_salida=uso.output_tokens,
            tokens_cache_lectura=uso.cache_read_input_tokens or 0,
            tokens_cache_escritura=uso.cache_creation_input_tokens or 0,
        ),
        # The model that actually answered (it differs from the requested one after a fallback).
        modelo=respuesta.model,
        motivo_fin=_MOTIVOS.get(respuesta.stop_reason, "herramientas" if llamadas else "fin"),
    )
