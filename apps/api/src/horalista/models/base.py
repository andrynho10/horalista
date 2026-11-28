"""Declarative base, shared column helpers and enums used across tables."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Deterministic constraint names: Alembic migrations stay stable and readable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class CreatedAtMixin:
    # timestamptz everywhere: Postgres stores UTC, Python gets aware datetimes.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def str_enum(enum_cls: type[StrEnum], name: str, length: int = 20) -> Enum:
    """Store enums as VARCHAR + CHECK instead of a native PG enum: easier to evolve."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=length,
        values_callable=lambda e: [member.value for member in e],
    )


class EstadoReserva(StrEnum):
    CONFIRMADA = "confirmada"
    CANCELADA = "cancelada"


class Origen(StrEnum):
    """Who performed an action. Useful for metrics ("bookings created by the agent")."""

    AGENTE = "agente"
    ADMIN = "admin"
    MCP = "mcp"
    SEED = "seed"


class Canal(StrEnum):
    WEB = "web"
    MCP = "mcp"


class EstadoConversacion(StrEnum):
    ACTIVA = "activa"
    ESCALADA = "escalada"
    CERRADA = "cerrada"


class RolMensaje(StrEnum):
    USUARIO = "usuario"
    ASISTENTE = "asistente"


class ResultadoTurno(StrEnum):
    EN_CURSO = "en_curso"
    COMPLETADO = "completado"
    LIMITE_PASOS = "limite_pasos"
    TIMEOUT = "timeout"
    ERROR_PROVEEDOR = "error_proveedor"
    RECHAZO_MODELO = "rechazo_modelo"
    ESCALADA = "escalada"  # conversation already handed to a human; no model call


class ResultadoHerramienta(StrEnum):
    OK = "ok"
    ERROR_VALIDACION = "error_validacion"  # arguments did not match the schema
    BLOQUEADA = "bloqueada"  # a guardrail said no
    REQUIERE_CONFIRMACION = "requiere_confirmacion"  # summary shown, waiting for the customer
    PROPUESTA = "propuesta"  # stored as an AccionPropuesta for a human
    ERROR_INTERNO = "error_interno"  # a bug; nothing was changed


class EstadoAccion(StrEnum):
    PENDIENTE = "pendiente"
    APROBADA = "aprobada"
    RECHAZADA = "rechazada"
