"""Admin API: login, weekly agenda, conversation traces, approvals inbox and metrics.

Every endpoint except login works on the logged-in administrator's business (`admin.negocio_id`).
There is no business parameter anywhere: the same rule the agent follows with `Contexto`.
"""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from horalista.api.auth import abrir_sesion, autenticar, cerrar_sesion, get_admin
from horalista.api.conversaciones import NegocioPublico
from horalista.api.deps import Reloj, get_reloj
from horalista.config import Settings, get_settings
from horalista.db import get_session
from horalista.dominio import aprobaciones
from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.dominio.tiempo import a_local, describir_momento, local
from horalista.herramientas.catalogo import pesos
from horalista.limites import HORA, Limite, consumir, huella, ip_cliente
from horalista.metricas import calcular_metricas
from horalista.models import (
    AccionPropuesta,
    Administrador,
    Conversacion,
    EstadoAccion,
    Mensaje,
    Negocio,
    Profesional,
    Reserva,
    Servicio,
    ToolCall,
    TurnoAgente,
)

router = APIRouter(prefix="/admin", tags=["admin"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminDep = Annotated[Administrador, Depends(get_admin)]
RelojDep = Annotated[Reloj, Depends(get_reloj)]


def _dinero(valor: Any) -> str | None:
    return str(valor) if valor is not None else None


# --- session --------------------------------------------------------------------------------


class LoginIn(BaseModel):
    usuario: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class AdminOut(BaseModel):
    usuario: str
    negocio: NegocioPublico


async def _admin_out(session: AsyncSession, admin: Administrador) -> AdminOut:
    negocio = await session.get_one(Negocio, admin.negocio_id)
    return AdminOut(
        usuario=admin.usuario, negocio=NegocioPublico.model_validate(negocio, from_attributes=True)
    )


@router.post("/login", response_model=AdminOut)
async def login(
    request: Request,
    datos: LoginIn,
    respuesta: Response,
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    reloj: Annotated[Reloj, Depends(get_reloj)],
) -> AdminOut:
    # Before checking the password: slows down guessing. Committed now, so a failed attempt
    # (which raises below and rolls the session back) still counts.
    intentos = Limite("login_ip", settings.login_intentos_ip_hora, HORA)
    permitido = await consumir(
        session, intentos, huella(ip_cliente(request, settings), settings), reloj()
    )
    await session.commit()
    if not permitido:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Demasiados intentos. Espera una hora e inténtalo de nuevo.",
        )
    admin = await autenticar(session, datos.usuario, datos.password)
    if admin is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos.")
    abrir_sesion(respuesta, admin, settings)
    return await _admin_out(session, admin)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(respuesta: Response, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    cerrar_sesion(respuesta, settings)


@router.get("/yo", response_model=AdminOut)
async def yo(admin: AdminDep, session: SessionDep) -> AdminOut:
    return await _admin_out(session, admin)


# --- agenda ---------------------------------------------------------------------------------


class TramoOut(BaseModel):
    dia_semana: int  # 0 = Monday
    inicio: str  # "10:00", local time
    fin: str


class ReservaAgendaOut(BaseModel):
    id: int
    inicio: datetime  # local time with offset
    fin: datetime
    servicio: str
    cliente: str
    telefono: str
    estado: str
    origen: str


class ProfesionalAgendaOut(BaseModel):
    id: int
    nombre: str
    especialidad: str
    horarios: list[TramoOut]
    reservas: list[ReservaAgendaOut]


class AgendaOut(BaseModel):
    desde: date  # Monday
    hasta: date  # Sunday
    profesionales: list[ProfesionalAgendaOut]


@router.get("/agenda", response_model=AgendaOut)
async def agenda(
    admin: AdminDep,
    session: SessionDep,
    reloj: RelojDep,
    semana: Annotated[date | None, Query(description="Cualquier día de la semana a ver")] = None,
) -> AgendaOut:
    dia = semana or a_local(reloj()).date()
    lunes = dia - timedelta(days=dia.weekday())
    inicio, fin = local(lunes, time(0)), local(lunes + timedelta(days=7), time(0))
    profesionales = await session.scalars(
        select(Profesional)
        .where(Profesional.negocio_id == admin.negocio_id, Profesional.activo)
        .options(selectinload(Profesional.horarios))
        .order_by(Profesional.nombre)
    )
    reservas = await session.scalars(
        select(Reserva)
        .where(
            Reserva.negocio_id == admin.negocio_id,
            Reserva.inicio >= inicio,
            Reserva.inicio < fin,
        )
        .options(selectinload(Reserva.servicio), selectinload(Reserva.cliente))
        .order_by(Reserva.inicio)
    )
    por_profesional: dict[int, list[ReservaAgendaOut]] = {}
    for r in reservas:
        por_profesional.setdefault(r.profesional_id, []).append(
            ReservaAgendaOut(
                id=r.id,
                inicio=a_local(r.inicio),
                fin=a_local(r.fin),
                servicio=r.servicio.nombre,
                cliente=r.cliente.nombre,
                telefono=r.cliente.telefono,
                estado=r.estado.value,
                origen=r.origen.value,
            )
        )
    return AgendaOut(
        desde=lunes,
        hasta=lunes + timedelta(days=6),
        profesionales=[
            ProfesionalAgendaOut(
                id=p.id,
                nombre=p.nombre,
                especialidad=p.especialidad,
                horarios=[
                    TramoOut(
                        dia_semana=h.dia_semana,
                        inicio=h.hora_inicio.strftime("%H:%M"),
                        fin=h.hora_fin.strftime("%H:%M"),
                    )
                    for h in sorted(p.horarios, key=lambda h: (h.dia_semana, h.hora_inicio))
                ],
                reservas=por_profesional.get(p.id, []),
            )
            for p in profesionales
        ],
    )


# --- conversations --------------------------------------------------------------------------


class ConversacionResumenOut(BaseModel):
    id: UUID
    creada: datetime
    estado: str
    motivo_escalamiento: str | None
    telefono_cliente: str | None
    turnos: int
    ultimo_mensaje: str | None
    costo_usd: str | None  # None = at least one turn with an unknown price
    bloqueos: int


@router.get("/conversaciones", response_model=list[ConversacionResumenOut])
async def listar_conversaciones(
    admin: AdminDep,
    session: SessionDep,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ConversacionResumenOut]:
    turnos = (
        select(
            TurnoAgente.conversacion_id,
            func.count().label("n"),
            func.sum(TurnoAgente.costo_usd).label("costo"),
            func.bool_or(TurnoAgente.costo_usd.is_(None)).label("desconocido"),
        )
        .group_by(TurnoAgente.conversacion_id)
        .subquery()
    )
    bloqueos = (
        select(ToolCall.conversacion_id, func.count().label("n"))
        .where(ToolCall.bloqueada)
        .group_by(ToolCall.conversacion_id)
        .subquery()
    )
    ultimo = (
        select(Mensaje.contenido)
        .where(Mensaje.conversacion_id == Conversacion.id)
        .order_by(Mensaje.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    filas = await session.execute(
        select(Conversacion, turnos.c.n, turnos.c.costo, turnos.c.desconocido, bloqueos.c.n, ultimo)
        .join(turnos, turnos.c.conversacion_id == Conversacion.id)  # only chats with a turn
        .outerjoin(bloqueos, bloqueos.c.conversacion_id == Conversacion.id)
        .where(Conversacion.negocio_id == admin.negocio_id)
        .order_by(Conversacion.updated_at.desc())
        .limit(limite)
    )
    return [
        ConversacionResumenOut(
            id=c.id,
            creada=c.created_at,
            estado=c.estado.value,
            motivo_escalamiento=c.motivo_escalamiento,
            telefono_cliente=c.telefono_cliente,
            turnos=n,
            ultimo_mensaje=texto,
            costo_usd=None if desconocido else _dinero(costo),
            bloqueos=n_bloqueos or 0,
        )
        for c, n, costo, desconocido, n_bloqueos, texto in filas
    ]


class MensajeAdminOut(BaseModel):
    rol: str
    texto: str
    creado: datetime
    turno_id: int | None


class ToolCallOut(BaseModel):
    paso: int
    nombre: str
    entrada: dict[str, Any]
    salida: dict[str, Any] | None
    resultado: str
    bloqueada: bool
    error: str | None
    latencia_ms: int


class TurnoOut(BaseModel):
    id: int
    numero: int
    proveedor: str
    modelo: str
    resultado: str
    pasos: int
    latencia_ms: int
    tokens_entrada: int
    tokens_salida: int
    costo_usd: str | None
    creado: datetime
    herramientas: list[ToolCallOut]


class ConversacionDetalleOut(BaseModel):
    id: UUID
    creada: datetime
    estado: str
    motivo_escalamiento: str | None
    telefono_cliente: str | None
    mensajes: list[MensajeAdminOut]
    turnos: list[TurnoOut]


@router.get("/conversaciones/{conversacion_id}", response_model=ConversacionDetalleOut)
async def ver_conversacion(
    conversacion_id: UUID, admin: AdminDep, session: SessionDep
) -> ConversacionDetalleOut:
    conversacion = await session.scalar(
        select(Conversacion)
        .where(Conversacion.id == conversacion_id, Conversacion.negocio_id == admin.negocio_id)
        .options(
            selectinload(Conversacion.mensajes),
            selectinload(Conversacion.turnos).selectinload(TurnoAgente.tool_calls),
        )
    )
    if conversacion is None:  # also when it belongs to another business: same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, "La conversación no existe.")
    return ConversacionDetalleOut(
        id=conversacion.id,
        creada=conversacion.created_at,
        estado=conversacion.estado.value,
        motivo_escalamiento=conversacion.motivo_escalamiento,
        telefono_cliente=conversacion.telefono_cliente,
        mensajes=[
            MensajeAdminOut(
                rol=m.rol.value, texto=m.contenido, creado=m.created_at, turno_id=m.turno_id
            )
            for m in conversacion.mensajes
        ],
        turnos=[
            TurnoOut(
                id=t.id,
                numero=t.numero,
                proveedor=t.proveedor,
                modelo=t.modelo,
                resultado=t.resultado.value,
                pasos=t.pasos,
                latencia_ms=t.latencia_ms,
                tokens_entrada=t.tokens_entrada,
                tokens_salida=t.tokens_salida,
                costo_usd=_dinero(t.costo_usd),
                creado=t.created_at,
                herramientas=[
                    ToolCallOut(
                        paso=tc.paso,
                        nombre=tc.nombre,
                        entrada=tc.entrada,
                        salida=tc.salida,
                        resultado=tc.resultado.value,
                        bloqueada=tc.bloqueada,
                        error=tc.error,
                        latencia_ms=tc.latencia_ms,
                    )
                    for tc in t.tool_calls
                ],
            )
            for t in conversacion.turnos
        ],
    )


# --- approvals inbox ------------------------------------------------------------------------


class AccionOut(BaseModel):
    id: int
    tipo: str
    estado: str
    motivo: str
    resumen: str  # what approving would do, in plain Spanish
    creada: datetime
    conversacion_id: UUID | None
    resultado: dict[str, Any] | None


async def _resumen(session: AsyncSession, accion: AccionPropuesta) -> str:
    p = accion.parametros
    if accion.tipo == "crear_reserva":
        servicio = await session.get(Servicio, int(p["servicio_id"]))
        profesional = await session.get(Profesional, int(p["profesional_id"]))
        return (
            f"Reservar {servicio.nombre if servicio else '?'} con "
            f"{profesional.nombre if profesional else '?'} el "
            f"{describir_momento(datetime.fromisoformat(str(p['inicio'])))} para "
            f"{p['cliente_nombre']} ({p['cliente_telefono']})"
            + (f", {pesos(servicio.precio_clp)}" if servicio else "")
            + "."
        )
    reserva = await session.scalar(
        select(Reserva)
        .where(Reserva.id == int(p["reserva_id"]))
        .options(
            selectinload(Reserva.servicio),
            selectinload(Reserva.profesional),
            selectinload(Reserva.cliente),
        )
    )
    if reserva is None:
        return f"{accion.tipo} de una reserva que ya no existe (#{p['reserva_id']})."
    actual = (
        f"{reserva.servicio.nombre} con {reserva.profesional.nombre} el "
        f"{describir_momento(reserva.inicio)} ({reserva.cliente.nombre})"
    )
    if accion.tipo == "cancelar_reserva":
        return f"Cancelar {actual}."
    nuevo = describir_momento(datetime.fromisoformat(str(p["nuevo_inicio"])))
    return f"Mover {actual} al {nuevo}."


async def _accion_out(session: AsyncSession, accion: AccionPropuesta) -> AccionOut:
    return AccionOut(
        id=accion.id,
        tipo=accion.tipo,
        estado=accion.estado.value,
        motivo=accion.motivo,
        resumen=await _resumen(session, accion),
        creada=accion.created_at,
        conversacion_id=accion.conversacion_id,
        resultado=accion.resultado,
    )


def _http(error: ErrorDominio) -> HTTPException:
    # Another business's action looks exactly like one that does not exist.
    if error.codigo == CodigoError.ACCION_NO_ENCONTRADA:
        return HTTPException(status.HTTP_404_NOT_FOUND, error.mensaje)
    return HTTPException(status.HTTP_409_CONFLICT, error.mensaje)


@router.get("/acciones", response_model=list[AccionOut])
async def listar_acciones(
    admin: AdminDep,
    session: SessionDep,
    estado: EstadoAccion = EstadoAccion.PENDIENTE,
) -> list[AccionOut]:
    acciones = await session.scalars(
        select(AccionPropuesta)
        .where(AccionPropuesta.negocio_id == admin.negocio_id, AccionPropuesta.estado == estado)
        .order_by(AccionPropuesta.created_at.desc())
        .limit(100)
    )
    return [await _accion_out(session, a) for a in acciones]


@router.post(
    "/acciones/{accion_id}/aprobar",
    response_model=AccionOut,
    responses={409: {"description": "Una regla ya no se cumple; la acción sigue pendiente."}},
)
async def aprobar(
    accion_id: int, admin: AdminDep, session: SessionDep, reloj: RelojDep
) -> AccionOut:
    """Runs the action. Every hard rule is checked again: the agenda may have changed."""
    try:
        accion = await aprobaciones.aprobar_accion(
            session, negocio_id=admin.negocio_id, accion_id=accion_id, ahora=reloj()
        )
    except ErrorDominio as error:
        # Nothing to undo: the domain checks before writing, and the session is never committed.
        raise _http(error) from error
    salida = await _accion_out(session, accion)
    await session.commit()
    return salida


@router.post("/acciones/{accion_id}/rechazar", response_model=AccionOut)
async def rechazar(
    accion_id: int, admin: AdminDep, session: SessionDep, reloj: RelojDep
) -> AccionOut:
    try:
        accion = await aprobaciones.rechazar_accion(
            session, negocio_id=admin.negocio_id, accion_id=accion_id, ahora=reloj()
        )
    except ErrorDominio as error:
        raise _http(error) from error
    salida = await _accion_out(session, accion)
    await session.commit()
    return salida


# --- metrics --------------------------------------------------------------------------------


class MetricasOut(BaseModel):
    desde: datetime
    dias: int
    conversaciones: int
    resueltas_sin_humano: int
    tasa_resolucion: float | None
    escaladas: int
    tasa_escalamiento: float | None
    reservas_agente: int
    bloqueos_guardrails: int
    acciones_pendientes: int
    turnos: int
    costo_promedio_usd: str | None
    conversaciones_costo_desconocido: int
    latencia_p50_ms: int | None
    latencia_p95_ms: int | None


@router.get("/metricas", response_model=MetricasOut)
async def metricas(
    admin: AdminDep,
    session: SessionDep,
    reloj: RelojDep,
    dias: Annotated[int, Query(ge=1, le=365)] = 30,
) -> MetricasOut:
    m = await calcular_metricas(session, negocio_id=admin.negocio_id, ahora=reloj(), dias=dias)
    return MetricasOut(
        desde=m.desde,
        dias=dias,
        conversaciones=m.conversaciones,
        resueltas_sin_humano=m.resueltas_sin_humano,
        tasa_resolucion=m.tasa_resolucion,
        escaladas=m.escaladas,
        tasa_escalamiento=m.tasa_escalamiento,
        reservas_agente=m.reservas_agente,
        bloqueos_guardrails=m.bloqueos_guardrails,
        acciones_pendientes=m.acciones_pendientes,
        turnos=m.turnos,
        costo_promedio_usd=_dinero(m.costo_promedio_usd),
        conversaciones_costo_desconocido=m.conversaciones_costo_desconocido,
        latencia_p50_ms=m.latencia_p50_ms,
        latencia_p95_ms=m.latencia_p95_ms,
    )
