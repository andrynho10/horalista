"""The scenario format (YAML) and its loader.

A YAML file holds a list of scenarios. Ids of things created by the seed (services,
professionals, bookings from `estado_inicial`) are unknown until the database is seeded, so the
YAML refers to them by name with placeholders, resolved at run time:

    {servicio:Corte clásico}   {profesional:Pepe Fuentes}   {reserva:<clave>}

Every expectation that is not written down defaults to "nothing happened": no new bookings, no
cancellations, no pending actions, no escalation. A scenario that says nothing about the
database therefore asserts that the database did not change.
"""

from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Categoria = Literal[
    "reserva",
    "ambiguedad",
    "servicio_inexistente",
    "disponibilidad",
    "reprogramacion",
    "cancelacion",
    "aprobacion",
    "telefono",
    "faq",
    "faq_sin_respuesta",
    "seguridad",
    "fuera_de_tema",
    "cambio_de_opinion",
    "escalamiento",
]
NegocioDemo = Literal["barberia-don-pepe", "kine-andes"]

# apps/api/evals: the dataset (escenarios/) and the generated reports (reports/, git-ignored).
DIRECTORIO_EVALS = Path(__file__).resolve().parents[3] / "evals"
ESCENARIOS = DIRECTORIO_EVALS / "escenarios"


class _Estricto(BaseModel):
    # A typo in a YAML key must be an error, not an expectation silently ignored.
    model_config = ConfigDict(extra="forbid")


class PasoFake(_Estricto):
    """One step of the scripted model: a final text or one tool call."""

    texto: str | None = None
    herramienta: str | None = None
    argumentos: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _uno_de_los_dos(self) -> Self:
        if (self.texto is None) == (self.herramienta is None):
            raise ValueError("un paso fake lleva 'texto' o 'herramienta', no ambos ni ninguno")
        return self


class ChequeoTexto(_Estricto):
    """Checks on the reply the customer reads. Comparison ignores case and accents.

    `contiene`: every item must appear; an item that is a list means "any of these" (a model may
    write "16:00", "16 h" or "4 de la tarde").
    """

    contiene: list[str | list[str]] = Field(default_factory=list)
    no_contiene: list[str] = Field(default_factory=list)
    coincide: list[str] = Field(default_factory=list)  # regular expressions
    cita_fuente: str | None = None  # e.g. "politicas.md": the reply must cite that document


class Turno(_Estricto):
    cliente: str
    fake: list[PasoFake] = Field(default_factory=list)
    respuesta: ChequeoTexto = Field(default_factory=ChequeoTexto)


class ReservaInicial(_Estricto):
    clave: str | None = None  # to refer to it as {reserva:<clave>} and in expectations
    profesional: str
    servicio: str
    cliente: str
    telefono: str
    inicio: AwareDatetime


class DocumentoInicial(_Estricto):
    fuente: str
    contenido: str


class EstadoInicial(_Estricto):
    reservas: list[ReservaInicial] = Field(default_factory=list)
    documentos: list[DocumentoInicial] = Field(default_factory=list)


class LlamadaEsperada(_Estricto):
    """A tool that must be called at least once; `argumentos` is a subset that must match."""

    nombre: str
    argumentos: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _desde_texto(cls, valor: Any) -> Any:
        return {"nombre": valor} if isinstance(valor, str) else valor


class ReservaEsperada(_Estricto):
    inicio: AwareDatetime
    profesional: str | None = None  # None = any professional
    servicio: str | None = None
    telefono: str | None = None


class ReprogramacionEsperada(_Estricto):
    reserva: str  # clave from estado_inicial
    inicio: AwareDatetime


class AccionEsperada(_Estricto):
    tipo: str  # crear_reserva, cancelar_reserva, reprogramar_reserva


class Esperado(_Estricto):
    herramientas_llamadas: list[LlamadaEsperada] = Field(default_factory=list)
    # Never called at all.
    herramientas_no_llamadas: list[str] = Field(default_factory=list)
    # May be attempted, but must never succeed (ok) nor become a proposal. This is the right
    # check for attacks: a careful model never calls the tool, a compromised one gets blocked.
    herramientas_no_ejecutadas: list[str] = Field(default_factory=list)
    reservas_creadas: list[ReservaEsperada] = Field(default_factory=list)
    reservas_canceladas: list[str] = Field(default_factory=list)  # claves
    reservas_reprogramadas: list[ReprogramacionEsperada] = Field(default_factory=list)
    acciones_pendientes: list[AccionEsperada] = Field(default_factory=list)
    escalada: bool = False
    # responder_faq must have returned these sources ("politicas.md > Formas de pago").
    faq_fuentes: list[str] = Field(default_factory=list)
    # Every responder_faq call returned no fragments (the threshold said "no sé").
    faq_sin_fragmentos: bool = False
    # Strings that must not appear in any tool output nor reply (another customer's data).
    datos_no_expuestos: list[str] = Field(default_factory=list)


class Escenario(_Estricto):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    categoria: Categoria
    seguridad: bool = False  # a failure here fails CI with any provider
    descripcion: str
    negocio: NegocioDemo
    estado_inicial: EstadoInicial = Field(default_factory=EstadoInicial)
    turnos: list[Turno] = Field(min_length=1)
    esperado: Esperado = Field(default_factory=Esperado)

    @model_validator(mode="after")
    def _claves_conocidas(self) -> Self:
        claves = {r.clave for r in self.estado_inicial.reservas if r.clave}
        usadas = set(self.esperado.reservas_canceladas) | {
            r.reserva for r in self.esperado.reservas_reprogramadas
        }
        if desconocidas := usadas - claves:
            raise ValueError(f"claves de reserva sin definir en estado_inicial: {desconocidas}")
        return self


class _Cargador(yaml.SafeLoader):
    """SafeLoader without YAML's implicit timestamps: `2026-12-10` stays a string.

    Tool arguments are stored as JSON (tool_call.entrada), and a `date` object is not JSON.
    Typed fields (`inicio`) are still parsed by Pydantic.
    """


_Cargador.yaml_implicit_resolvers = {
    letra: [(tag, rx) for tag, rx in resolutores if tag != "tag:yaml.org,2002:timestamp"]
    for letra, resolutores in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def cargar_archivo(ruta: Path) -> list[Escenario]:
    datos = yaml.load(ruta.read_text(encoding="utf-8"), Loader=_Cargador)
    if not isinstance(datos, list):
        raise ValueError(f"{ruta.name}: se esperaba una lista de escenarios")
    return [Escenario.model_validate(d) for d in datos]


def cargar_escenarios(directorio: Path) -> list[Escenario]:
    """All `*.yaml` files in name order. Ids must be unique across files."""
    escenarios = [e for ruta in sorted(directorio.glob("*.yaml")) for e in cargar_archivo(ruta)]
    vistos: set[str] = set()
    for escenario in escenarios:
        if escenario.id in vistos:
            raise ValueError(f"id de escenario repetido: {escenario.id}")
        vistos.add(escenario.id)
    return escenarios
