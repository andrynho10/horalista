"""Customers, bookings and actions that wait for human approval."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import (
    Base,
    CreatedAtMixin,
    EstadoAccion,
    EstadoReserva,
    Origen,
    str_enum,
)
from horalista.models.negocio import Negocio, Profesional, Servicio

# Chilean mobile number in E.164: +569 followed by 8 digits.
TELEFONO_CL_REGEX = r"^\+569[0-9]{8}$"


class Cliente(CreatedAtMixin, Base):
    __tablename__ = "cliente"
    __table_args__ = (
        UniqueConstraint("negocio_id", "telefono", name="uq_cliente_negocio_telefono"),
        # Defence in depth: the domain layer validates too, but the DB has the last word.
        CheckConstraint(f"telefono ~ '{TELEFONO_CL_REGEX}'", name="telefono_chileno"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    nombre: Mapped[str] = mapped_column(String(120))
    telefono: Mapped[str] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    negocio: Mapped[Negocio] = relationship()


class Reserva(CreatedAtMixin, Base):
    """A booking. Times are stored in UTC (timestamptz).

    The no-overlap rule lives in the database as an EXCLUDE constraint, created in the
    migration: two *confirmed* bookings of the same professional can never overlap, even if
    two requests race each other.
    """

    __tablename__ = "reserva"
    __table_args__ = (CheckConstraint("fin > inicio", name="rango_valido"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    servicio_id: Mapped[int] = mapped_column(ForeignKey("servicio.id"))
    profesional_id: Mapped[int] = mapped_column(ForeignKey("profesional.id"), index=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("cliente.id"), index=True)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fin: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    estado: Mapped[EstadoReserva] = mapped_column(
        str_enum(EstadoReserva, "estado_reserva"), default=EstadoReserva.CONFIRMADA
    )
    origen: Mapped[Origen] = mapped_column(str_enum(Origen, "origen_reserva"))
    cancelada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    negocio: Mapped[Negocio] = relationship()
    servicio: Mapped[Servicio] = relationship()
    profesional: Mapped[Profesional] = relationship()
    cliente: Mapped[Cliente] = relationship()


class AccionPropuesta(CreatedAtMixin, Base):
    """A sensitive action the agent wanted to perform. It is stored, not executed, until an
    administrator approves it (human-in-the-loop)."""

    __tablename__ = "accion_propuesta"

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    conversacion_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("conversacion.id", ondelete="SET NULL")
    )
    # Name of the tool that would run, plus its validated arguments.
    tipo: Mapped[str] = mapped_column(String(60))
    parametros: Mapped[dict[str, Any]] = mapped_column(JSONB)
    motivo: Mapped[str] = mapped_column(Text)
    estado: Mapped[EstadoAccion] = mapped_column(
        str_enum(EstadoAccion, "estado_accion"), default=EstadoAccion.PENDIENTE, index=True
    )
    resultado: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resuelta_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
