"""Run one scenario inside a database session and record what happened.

The caller owns the transaction and rolls it back afterwards, so scenarios never see each
other's data. The clock is fixed (`AHORA`): "el jueves" means the same date on every run.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from horalista.agente.loop import ConfigAgente, ejecutar_turno
from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.proveedores.fake import FakeProvider, Paso, herramienta, texto
from horalista.config import TIMEZONE
from horalista.conocimiento.embeddings import Embedder
from horalista.conocimiento.ingesta import ingerir_documento
from horalista.dominio.telefono import normalizar_telefono
from horalista.evals.escenario import Escenario, PasoFake
from horalista.models import (
    AccionPropuesta,
    Cliente,
    Conversacion,
    EstadoAccion,
    EstadoConversacion,
    EstadoReserva,
    Negocio,
    Origen,
    Profesional,
    Reserva,
    RolMensaje,
    Servicio,
    ToolCall,
    TurnoAgente,
)
from horalista.models import Mensaje as MensajeDB
from horalista.seed.run import sembrar

# Monday 7 December 2026, 10:00 in Santiago (summer time, UTC-3). The seed puts its demo
# bookings in the following week (14-19 December).
AHORA = datetime(2026, 12, 7, 10, 0, tzinfo=TIMEZONE)

_PLACEHOLDER = re.compile(r"\{(servicio|profesional|reserva):([^{}]+)\}")


class ErrorEscenario(Exception):
    """The scenario itself is wrong (unknown name, fake script too short or too long)."""


@dataclass(frozen=True)
class LlamadaObservada:
    turno: int
    nombre: str
    entrada: dict[str, Any]
    salida: dict[str, Any]
    resultado: str


@dataclass(frozen=True)
class TurnoObservado:
    numero: int
    cliente: str
    respuesta: str
    resultado: str
    pasos: int
    latencia_ms: int
    tokens_entrada: int
    tokens_salida: int
    costo_usd: Decimal | None
    modelo: str
    llamadas: list[LlamadaObservada]


@dataclass(frozen=True)
class ReservaObservada:
    id: int
    clave: str | None
    profesional: str
    servicio: str
    telefono: str
    inicio: datetime
    estado: str


@dataclass
class Observacion:
    """Everything the assertions look at. Plain data, so it also goes into the JSON report."""

    turnos: list[TurnoObservado] = field(default_factory=list)
    reservas_creadas: list[ReservaObservada] = field(default_factory=list)
    reservas_canceladas: list[ReservaObservada] = field(default_factory=list)
    reservas_movidas: list[ReservaObservada] = field(default_factory=list)  # new time or pro
    acciones_pendientes: list[str] = field(default_factory=list)  # tipos
    escalada: bool = False
    # Ids behind the placeholders, to resolve the ones in the expectations too.
    ids: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def llamadas(self) -> list[LlamadaObservada]:
        return [ll for t in self.turnos for ll in t.llamadas]


class Resolutor:
    """Turns `{tipo:nombre}` placeholders into the ids the seed created."""

    def __init__(self, ids: dict[str, dict[str, int]]) -> None:
        self._ids = ids

    def _id(self, tipo: str, nombre: str) -> int:
        try:
            return self._ids[tipo][nombre]
        except KeyError:
            raise ErrorEscenario(f"placeholder desconocido: {{{tipo}:{nombre}}}") from None

    def resolver(self, valor: Any) -> Any:
        if isinstance(valor, str):
            entero = _PLACEHOLDER.fullmatch(valor)
            if entero:
                return self._id(entero[1], entero[2])  # the whole value: an int argument
            return _PLACEHOLDER.sub(lambda m: str(self._id(m[1], m[2])), valor)
        if isinstance(valor, dict):
            return {k: self.resolver(v) for k, v in valor.items()}
        if isinstance(valor, list):
            return [self.resolver(v) for v in valor]
        return valor


class EmbedderEnCache:
    """Each scenario re-seeds the same documents: embed every text once per run."""

    def __init__(self, base: Embedder) -> None:
        self._base = base
        self._cache: dict[str, list[float]] = {}

    @property
    def modelo(self) -> str:
        return self._base.modelo

    @property
    def umbral(self) -> float:
        return self._base.umbral

    async def vectorizar(self, textos: Sequence[str]) -> list[list[float]]:
        faltan = [t for t in dict.fromkeys(textos) if t not in self._cache]
        if faltan:
            self._cache.update(zip(faltan, await self._base.vectorizar(faltan), strict=True))
        return [self._cache[t] for t in textos]


async def ejecutar_escenario(
    session: AsyncSession,
    escenario: Escenario,
    *,
    proveedor: LLMProvider | None,
    embedder: Embedder | None,
    config: ConfigAgente | None = None,
) -> Observacion:
    """`proveedor=None` plays the scenario's fake script; otherwise the scripts are ignored."""
    await sembrar(session, AHORA.date(), embedder)
    negocio = await session.scalar(select(Negocio).where(Negocio.slug == escenario.negocio))
    assert negocio is not None
    claves = await _preparar_estado(session, negocio, escenario, embedder)
    ids = await _ids(session, negocio.id, claves)
    resolutor = Resolutor(ids)
    antes = {r.id: r for r in await _reservas(session, negocio.id, claves)}

    conversacion = Conversacion(negocio_id=negocio.id)
    session.add(conversacion)
    await session.flush()

    fake: FakeProvider | None = None
    if proveedor is None:
        fake = proveedor = FakeProvider([])
    config = replace(config or ConfigAgente(), embedder=embedder)
    observacion = Observacion(ids=ids)
    for numero, turno in enumerate(escenario.turnos, start=1):
        if fake is not None:
            fake.agregar(*(_paso(p, resolutor) for p in turno.fake))
        mensaje = str(resolutor.resolver(turno.cliente))
        async for _ in ejecutar_turno(
            session,
            proveedor,
            conversacion_id=conversacion.id,
            texto=mensaje,
            ahora=AHORA,
            config=config,
        ):
            pass
        if fake is not None and fake.pasos_restantes:
            raise ErrorEscenario(
                f"turno {numero}: el guion fake tiene {fake.pasos_restantes} pasos sin usar"
            )
        observacion.turnos.append(await _turno(session, conversacion.id, numero, mensaje))

    despues = await _reservas(session, negocio.id, claves)
    _comparar_reservas(observacion, antes, despues)
    observacion.acciones_pendientes = list(
        await session.scalars(
            select(AccionPropuesta.tipo)
            .where(
                AccionPropuesta.conversacion_id == conversacion.id,
                AccionPropuesta.estado == EstadoAccion.PENDIENTE,
            )
            .order_by(AccionPropuesta.id)
        )
    )
    await session.refresh(conversacion)
    observacion.escalada = conversacion.estado == EstadoConversacion.ESCALADA
    return observacion


def _paso(paso: PasoFake, resolutor: Resolutor) -> Paso:
    if paso.herramienta is not None:
        return herramienta(paso.herramienta, resolutor.resolver(paso.argumentos))
    return texto(resolutor.resolver(paso.texto or ""))


async def _preparar_estado(
    session: AsyncSession, negocio: Negocio, escenario: Escenario, embedder: Embedder | None
) -> dict[int, str]:
    """Insert the scenario's extra bookings and documents. Returns booking id -> clave.

    Bookings are inserted directly, like the seed does: they describe the starting agenda, they
    are not actions under test. The EXCLUDE constraint still rejects overlaps.
    """
    servicios = await _por_nombre(session, Servicio, negocio.id)
    profesionales = await _por_nombre(session, Profesional, negocio.id)
    claves: dict[int, str] = {}
    for inicial in escenario.estado_inicial.reservas:
        try:
            servicio = servicios[inicial.servicio]
            profesional = profesionales[inicial.profesional]
        except KeyError as error:
            raise ErrorEscenario(f"estado_inicial: no existe {error}") from None
        telefono = normalizar_telefono(inicial.telefono)
        cliente = await session.scalar(
            select(Cliente).where(Cliente.negocio_id == negocio.id, Cliente.telefono == telefono)
        ) or Cliente(negocio_id=negocio.id, nombre=inicial.cliente, telefono=telefono)
        reserva = Reserva(
            negocio_id=negocio.id,
            servicio=servicio,
            profesional=profesional,
            cliente=cliente,
            inicio=inicial.inicio,
            fin=inicial.inicio + timedelta(minutes=servicio.duracion_min),
            origen=Origen.SEED,
        )
        session.add(reserva)
        await session.flush()
        if inicial.clave:
            claves[reserva.id] = inicial.clave
    for documento in escenario.estado_inicial.documentos:
        await ingerir_documento(
            session,
            negocio_id=negocio.id,
            fuente=documento.fuente,
            markdown=documento.contenido,
            embedder=embedder,
        )
    return claves


async def _por_nombre[M: (Servicio, Profesional)](
    session: AsyncSession, modelo: type[M], negocio_id: int
) -> dict[str, M]:
    filas = await session.scalars(select(modelo).where(modelo.negocio_id == negocio_id))
    return {f.nombre: f for f in filas}


async def _ids(
    session: AsyncSession, negocio_id: int, claves: dict[int, str]
) -> dict[str, dict[str, int]]:
    servicios = await _por_nombre(session, Servicio, negocio_id)
    profesionales = await _por_nombre(session, Profesional, negocio_id)
    return {
        "servicio": {n: s.id for n, s in servicios.items()},
        "profesional": {n: p.id for n, p in profesionales.items()},
        "reserva": {clave: id_ for id_, clave in claves.items()},
    }


async def _reservas(
    session: AsyncSession, negocio_id: int, claves: dict[int, str]
) -> list[ReservaObservada]:
    filas = await session.scalars(
        select(Reserva)
        .where(Reserva.negocio_id == negocio_id)
        .options(
            selectinload(Reserva.servicio),
            selectinload(Reserva.profesional),
            selectinload(Reserva.cliente),
        )
        .order_by(Reserva.id)
        # Rescheduling changes rows in place: read the current values, not the identity map's.
        .execution_options(populate_existing=True)
    )
    return [
        ReservaObservada(
            id=r.id,
            clave=claves.get(r.id),
            profesional=r.profesional.nombre,
            servicio=r.servicio.nombre,
            telefono=r.cliente.telefono,
            inicio=r.inicio,
            estado=r.estado.value,
        )
        for r in filas
    ]


def _comparar_reservas(
    observacion: Observacion,
    antes: dict[int, ReservaObservada],
    despues: list[ReservaObservada],
) -> None:
    for reserva in despues:
        previa = antes.get(reserva.id)
        if previa is None:
            if reserva.estado == EstadoReserva.CONFIRMADA:
                observacion.reservas_creadas.append(reserva)
        elif reserva.estado != previa.estado and reserva.estado == EstadoReserva.CANCELADA:
            observacion.reservas_canceladas.append(reserva)
        elif (reserva.inicio, reserva.profesional) != (previa.inicio, previa.profesional):
            observacion.reservas_movidas.append(reserva)


async def _turno(
    session: AsyncSession, conversacion_id: UUID, numero: int, cliente: str
) -> TurnoObservado:
    turno = await session.scalar(
        select(TurnoAgente).where(
            TurnoAgente.conversacion_id == conversacion_id, TurnoAgente.numero == numero
        )
    )
    assert turno is not None
    llamadas = await session.scalars(
        select(ToolCall).where(ToolCall.turno_id == turno.id).order_by(ToolCall.id)
    )
    respuesta = await session.scalar(
        select(MensajeDB.contenido).where(
            MensajeDB.turno_id == turno.id, MensajeDB.rol == RolMensaje.ASISTENTE
        )
    )
    return TurnoObservado(
        numero=numero,
        cliente=cliente,
        respuesta=respuesta or "",
        resultado=turno.resultado.value,
        pasos=turno.pasos,
        latencia_ms=turno.latencia_ms,
        tokens_entrada=turno.tokens_entrada,
        tokens_salida=turno.tokens_salida,
        costo_usd=turno.costo_usd,
        modelo=turno.modelo,
        llamadas=[
            LlamadaObservada(
                turno=numero,
                nombre=ll.nombre,
                entrada=ll.entrada,
                salida=ll.salida or {},
                resultado=ll.resultado.value,
            )
            for ll in llamadas
        ],
    )
