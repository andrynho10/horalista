"""How a tool is defined. Tools are declared once and shared by the agent and the MCP server."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.agente.tipos import DefinicionHerramienta
from horalista.conocimiento.embeddings import Embedder
from horalista.dominio.errores import RequiereAprobacion
from horalista.models import Conversacion, Negocio, Origen


class Riesgo(StrEnum):
    READ = "read"  # only reads
    WRITE = "write"  # creates something new (a booking, an escalation)
    SENSITIVE = "sensitive"  # changes or removes something that already exists


class BloqueoGuardrail(Exception):
    """A tool-layer guardrail refused the call (confirmation missing, phone mismatch...)."""

    def __init__(self, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


@dataclass
class Contexto:
    """Everything a tool may need that does NOT come from the model.

    The business and the conversation come from the request, never from the model's arguments:
    a prompt injection cannot make a tool act on another business.
    """

    session: AsyncSession
    negocio: Negocio
    ahora: datetime
    origen: Origen
    conversacion: Conversacion | None = None  # None outside the chat (e.g. MCP)
    turno_numero: int = 0
    # MCP: sensitive tools are only allowed to create proposals for a human.
    solo_propuestas_sensibles: bool = False
    # FAQ search. None = Postgres full-text search instead of vectors.
    embedder: Embedder | None = None


def _a_utc(momento: datetime) -> datetime:
    return momento.astimezone(UTC)


# A datetime that must carry a timezone; normalised to UTC so equal moments compare equal.
MomentoUTC = Annotated[AwareDatetime, AfterValidator(_a_utc)]


class Entrada(BaseModel):
    # extra="forbid": an invented argument is a validation error, not silently ignored.
    model_config = ConfigDict(extra="forbid")


class EntradaConfirmable(Entrada):
    confirmado: bool = Field(
        default=False,
        description=(
            "false para preparar la acción y obtener el resumen que debes mostrar al cliente. "
            "true solo después de que el cliente confirmó ese resumen en su último mensaje."
        ),
    )


class SalidaConResumen(BaseModel):
    resumen: str


@dataclass(frozen=True)
class Herramienta[E: Entrada, S: BaseModel]:
    nombre: str
    descripcion: str
    entrada: type[E]
    salida: type[S]
    riesgo: Riesgo
    ejecutar: Callable[[Contexto, E], Awaitable[S]]
    # Two-step confirmation guard (see ejecutor.py). Requires `entrada` to be confirmable.
    requiere_confirmacion: bool = False
    # Name of the input field with the customer's phone, bound to the conversation.
    campo_telefono: str | None = None
    # How to turn the call into a proposal when only proposals are allowed (MCP).
    como_propuesta: Callable[[Contexto, E], RequiereAprobacion] | None = None

    def definicion(self) -> DefinicionHerramienta:
        return DefinicionHerramienta(
            nombre=self.nombre,
            descripcion=self.descripcion,
            esquema=_esquema_limpio(self.entrada.model_json_schema()),
        )


def _esquema_limpio(esquema: dict[str, Any]) -> dict[str, Any]:
    """Drop Pydantic's auto-generated titles: noise for the model, tokens for us."""
    limpio = {k: v for k, v in esquema.items() if k != "title"}
    if "properties" in limpio:
        limpio["properties"] = {
            nombre: {k: v for k, v in prop.items() if k != "title"}
            for nombre, prop in limpio["properties"].items()
        }
    return limpio
