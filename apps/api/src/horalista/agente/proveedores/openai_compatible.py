"""OpenAI Chat Completions, and any server that speaks the same API (Ollama does)."""

import json
from typing import Any, cast

import openai
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam, ChatCompletionToolParam

from horalista.agente.tipos import (
    DefinicionHerramienta,
    ErrorProveedor,
    LlamadaHerramienta,
    Mensaje,
    MotivoFin,
    RespuestaModelo,
    Uso,
)

_MOTIVOS: dict[str | None, MotivoFin] = {
    "tool_calls": "herramientas",
    "length": "limite_tokens",
    "content_filter": "rechazo",
}


class OpenAIProvider:
    nombre = "openai"

    def __init__(
        self,
        *,
        modelo: str,
        api_key: str | None = None,
        base_url: str | None = None,
        cliente: openai.AsyncOpenAI | None = None,
    ) -> None:
        if not modelo:
            raise ValueError(f"LLM_MODEL es obligatorio con el proveedor '{self.nombre}'.")
        self.modelo = modelo
        self._cliente = cliente or openai.AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=60.0, max_retries=2
        )

    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo:
        try:
            respuesta = await self._cliente.chat.completions.create(
                model=self.modelo,
                messages=a_mensajes_openai(f"{sistema}\n\n{contexto}", mensajes),
                tools=a_herramientas_openai(herramientas),
            )
        except openai.APIStatusError as error:
            raise ErrorProveedor(f"{self.nombre} respondió {error.status_code}") from error
        except openai.APIConnectionError as error:  # includes timeouts
            raise ErrorProveedor(f"No se pudo conectar con {self.nombre}: {error}") from error
        return desde_respuesta_openai(respuesta)


class OllamaProvider(OpenAIProvider):
    """Local models through Ollama's OpenAI-compatible endpoint. No API key, no cost."""

    nombre = "ollama"

    def __init__(self, *, modelo: str, base_url: str = "http://localhost:11434/v1") -> None:
        super().__init__(modelo=modelo, api_key="ollama", base_url=base_url)


def a_herramientas_openai(
    herramientas: list[DefinicionHerramienta],
) -> list[ChatCompletionToolParam]:
    return [
        {
            "type": "function",
            "function": {"name": h.nombre, "description": h.descripcion, "parameters": h.esquema},
        }
        for h in herramientas
    ]


def a_mensajes_openai(sistema: str, mensajes: list[Mensaje]) -> list[ChatCompletionMessageParam]:
    salida: list[dict[str, Any]] = [{"role": "system", "content": sistema}]
    for mensaje in mensajes:
        if mensaje.rol == "usuario":
            salida.append({"role": "user", "content": mensaje.texto})
        elif mensaje.rol == "herramienta":
            salida.append(
                {"role": "tool", "tool_call_id": mensaje.llamada_id, "content": mensaje.texto}
            )
        else:
            asistente: dict[str, Any] = {"role": "assistant", "content": mensaje.texto or None}
            if mensaje.llamadas:
                asistente["tool_calls"] = [
                    {
                        "id": ll.id,
                        "type": "function",
                        "function": {"name": ll.nombre, "arguments": json.dumps(ll.argumentos)},
                    }
                    for ll in mensaje.llamadas
                ]
            salida.append(asistente)
    return cast(list[ChatCompletionMessageParam], salida)


def _argumentos(crudos: str) -> dict[str, Any]:
    """Models sometimes emit invalid JSON. Keep it, so schema validation reports it to the model
    as a normal error instead of crashing the turn."""
    try:
        valor = json.loads(crudos or "{}")
    except json.JSONDecodeError:
        return {"_json_invalido": crudos}
    return valor if isinstance(valor, dict) else {"_json_invalido": crudos}


def desde_respuesta_openai(respuesta: ChatCompletion) -> RespuestaModelo:
    eleccion = respuesta.choices[0]
    llamadas = [
        LlamadaHerramienta(
            id=ll.id, nombre=ll.function.name, argumentos=_argumentos(ll.function.arguments)
        )
        for ll in (eleccion.message.tool_calls or [])
        if ll.type == "function"
    ]
    uso = respuesta.usage
    return RespuestaModelo(
        mensaje=Mensaje(rol="asistente", texto=eleccion.message.content or "", llamadas=llamadas),
        uso=Uso(
            tokens_entrada=uso.prompt_tokens if uso else 0,
            tokens_salida=uso.completion_tokens if uso else 0,
        ),
        modelo=respuesta.model,
        motivo_fin=_MOTIVOS.get(eleccion.finish_reason, "herramientas" if llamadas else "fin"),
    )
