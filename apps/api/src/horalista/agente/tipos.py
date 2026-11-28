"""Provider-neutral types for the agent loop.

The loop only speaks these types. Each provider translates them to and from its own SDK, so the
loop never imports `anthropic` or `openai`, and switching models is a configuration change.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field


class LlamadaHerramienta(BaseModel):
    """The model asking us to run a tool. `id` links it to its result."""

    id: str
    nombre: str
    argumentos: dict[str, Any] = Field(default_factory=dict)


class Mensaje(BaseModel):
    """One entry of the conversation as the model sees it.

    - rol="usuario": what the customer wrote.
    - rol="asistente": the model's text and/or tool calls.
    - rol="herramienta": the result of one tool call (`llamada_id` says which).
    """

    rol: Literal["usuario", "asistente", "herramienta"]
    texto: str = ""
    llamadas: list[LlamadaHerramienta] = Field(default_factory=list)
    llamada_id: str | None = None
    es_error: bool = False
    # The provider's raw message, replayed unchanged when the same provider/model continues the
    # conversation. Needed for Claude: its thinking blocks must be sent back exactly as received.
    crudo: dict[str, Any] | None = None


class Uso(BaseModel):
    tokens_entrada: int = 0
    tokens_salida: int = 0
    tokens_cache_lectura: int = 0
    tokens_cache_escritura: int = 0

    def __add__(self, otro: "Uso") -> "Uso":
        return Uso(
            tokens_entrada=self.tokens_entrada + otro.tokens_entrada,
            tokens_salida=self.tokens_salida + otro.tokens_salida,
            tokens_cache_lectura=self.tokens_cache_lectura + otro.tokens_cache_lectura,
            tokens_cache_escritura=self.tokens_cache_escritura + otro.tokens_cache_escritura,
        )

    @property
    def tokens_entrada_total(self) -> int:
        return self.tokens_entrada + self.tokens_cache_lectura + self.tokens_cache_escritura


MotivoFin = Literal["fin", "herramientas", "rechazo", "limite_tokens"]


class RespuestaModelo(BaseModel):
    mensaje: Mensaje  # always rol="asistente"
    uso: Uso = Field(default_factory=Uso)
    modelo: str
    motivo_fin: MotivoFin


class DefinicionHerramienta(BaseModel):
    """What the model is told about a tool: name, description and JSON Schema of its input."""

    nombre: str
    descripcion: str
    esquema: dict[str, Any]


class ErrorProveedor(Exception):
    """The provider failed (network, rate limit, invalid key...). Wraps SDK-specific errors."""
