"""The interface every LLM provider implements."""

from typing import Protocol

from horalista.agente.tipos import DefinicionHerramienta, Mensaje, RespuestaModelo


class LLMProvider(Protocol):
    """One call to a model: system prompt + conversation + available tools -> one response.

    A Protocol (structural typing): any class with these attributes and this method is a
    provider; no inheritance needed. Implementations must raise `ErrorProveedor` for failures.

    The system prompt comes in two parts so providers with prompt caching can cache the stable
    one: `sistema` (instructions, same for every turn) and `contexto` (current date and time).
    """

    nombre: str  # "anthropic", "openai", "ollama", "fake"
    modelo: str

    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo: ...
