"""A deterministic, scripted "model" for tests, evals and offline demos.

A script is a list of steps. Each call to `generar` consumes the next step. A step is either a
ready `RespuestaModelo` or a function that builds one from the conversation so far (useful when
the next call needs an id returned by a previous tool, e.g. the booking id).
"""

from collections import deque
from collections.abc import Callable, Sequence
from typing import Any
from uuid import uuid4

from horalista.agente.tipos import (
    DefinicionHerramienta,
    LlamadaHerramienta,
    Mensaje,
    RespuestaModelo,
    Uso,
)

Paso = RespuestaModelo | Callable[[list[Mensaje]], RespuestaModelo]

MODO_DEMO = (
    "Estoy en modo demo sin modelo de lenguaje (LLM_PROVIDER=fake), así que no puedo entender "
    "mensajes. Configura LLM_PROVIDER=anthropic, openai u ollama para probar el agente real."
)


class GuionAgotado(Exception):
    """The agent asked the fake model for more steps than the script has: a test bug."""


def _uso_estimado(mensajes: list[Mensaje], salida: str) -> Uso:
    # Rough, deterministic token estimate (~4 characters per token) so metrics are not all zero.
    entrada = sum(len(m.texto) + len(str(m.llamadas)) for m in mensajes)
    return Uso(tokens_entrada=entrada // 4, tokens_salida=len(salida) // 4)


def texto(contenido: str) -> RespuestaModelo:
    """A final answer with no tool calls."""
    return RespuestaModelo(
        mensaje=Mensaje(rol="asistente", texto=contenido), modelo="fake", motivo_fin="fin"
    )


def herramienta(
    nombre: str, argumentos: dict[str, Any] | None = None, comentario: str = ""
) -> RespuestaModelo:
    """A step that calls one tool."""
    return llamadas([(nombre, argumentos or {})], comentario)


def llamadas(
    pedidos: Sequence[tuple[str, dict[str, Any]]], comentario: str = ""
) -> RespuestaModelo:
    """A step that calls several tools in parallel."""
    return RespuestaModelo(
        mensaje=Mensaje(
            rol="asistente",
            texto=comentario,
            llamadas=[
                LlamadaHerramienta(id=f"fake_{uuid4().hex[:8]}", nombre=n, argumentos=a)
                for n, a in pedidos
            ],
        ),
        modelo="fake",
        motivo_fin="herramientas",
    )


class FakeProvider:
    nombre = "fake"

    def __init__(self, pasos: Sequence[Paso] | None = None, modelo: str = "fake-guion") -> None:
        """`pasos=None` = demo mode: always answers with a fixed explanation."""
        self.modelo = modelo
        self._pasos: deque[Paso] | None = deque(pasos) if pasos is not None else None
        self.llamadas_recibidas: list[list[Mensaje]] = []  # for test assertions

    @property
    def pasos_restantes(self) -> int:
        return len(self._pasos) if self._pasos is not None else 0

    def agregar(self, *pasos: Paso) -> None:
        """Append steps for the next customer turn (multi-turn tests and evals)."""
        if self._pasos is None:
            self._pasos = deque()
        self._pasos.extend(pasos)

    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo:
        self.llamadas_recibidas.append(list(mensajes))
        if self._pasos is None:
            respuesta = texto(MODO_DEMO)
        elif not self._pasos:
            raise GuionAgotado(
                f"El guion no tiene más pasos (llamada {len(self.llamadas_recibidas)})."
            )
        else:
            paso = self._pasos.popleft()
            respuesta = paso(mensajes) if callable(paso) else paso
        salida = respuesta.mensaje.texto + str(respuesta.mensaje.llamadas)
        return respuesta.model_copy(
            update={"uso": _uso_estimado(mensajes, salida), "modelo": self.modelo}
        )
