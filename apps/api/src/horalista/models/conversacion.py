"""Conversations, their messages, agent turns and the trace of every tool call."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import (
    Base,
    Canal,
    CreatedAtMixin,
    EstadoConversacion,
    ResultadoHerramienta,
    ResultadoTurno,
    RolMensaje,
    str_enum,
)


class Conversacion(CreatedAtMixin, Base):
    __tablename__ = "conversacion"

    # UUID because the id appears in public URLs: it must not be guessable.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("cliente.id", ondelete="SET NULL"))
    canal: Mapped[Canal] = mapped_column(str_enum(Canal, "canal"), default=Canal.WEB)
    estado: Mapped[EstadoConversacion] = mapped_column(
        str_enum(EstadoConversacion, "estado_conversacion"), default=EstadoConversacion.ACTIVA
    )
    motivo_escalamiento: Mapped[str | None] = mapped_column(Text)
    # The first phone number used in this conversation. Later tool calls with a different
    # number are blocked (see herramientas/ejecutor.py).
    telefono_cliente: Mapped[str | None] = mapped_column(String(20))
    # The action summary the agent showed the customer and is waiting for them to confirm:
    # {"herramienta": ..., "argumentos": {...}, "turno": n}. One at a time.
    confirmacion_pendiente: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    mensajes: Mapped[list["Mensaje"]] = relationship(
        back_populates="conversacion", order_by="Mensaje.id", cascade="all, delete-orphan"
    )
    turnos: Mapped[list["TurnoAgente"]] = relationship(
        back_populates="conversacion", order_by="TurnoAgente.numero", cascade="all, delete-orphan"
    )
    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="conversacion", order_by="ToolCall.id", cascade="all, delete-orphan"
    )


class Mensaje(CreatedAtMixin, Base):
    """What the customer and the assistant said, as shown in the chat (no tool details)."""

    __tablename__ = "mensaje"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversacion.id", ondelete="CASCADE"), index=True
    )
    turno_id: Mapped[int | None] = mapped_column(ForeignKey("turno_agente.id", ondelete="CASCADE"))
    rol: Mapped[RolMensaje] = mapped_column(str_enum(RolMensaje, "rol_mensaje"))
    contenido: Mapped[str] = mapped_column(Text)

    conversacion: Mapped[Conversacion] = relationship(back_populates="mensajes")


class TurnoAgente(CreatedAtMixin, Base):
    """One customer message and everything the agent did to answer it: observability and the
    replayable transcript (provider-neutral messages, including tool calls and results)."""

    __tablename__ = "turno_agente"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversacion.id", ondelete="CASCADE"), index=True
    )
    numero: Mapped[int] = mapped_column(Integer)  # 1, 2, 3... within the conversation
    proveedor: Mapped[str] = mapped_column(String(30))
    modelo: Mapped[str] = mapped_column(String(80))
    tokens_entrada: Mapped[int] = mapped_column(Integer, default=0)
    tokens_salida: Mapped[int] = mapped_column(Integer, default=0)
    # NULL when the model's price is unknown: better no number than an invented one.
    costo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latencia_ms: Mapped[int] = mapped_column(Integer, default=0)
    pasos: Mapped[int] = mapped_column(Integer, default=0)
    resultado: Mapped[ResultadoTurno] = mapped_column(
        str_enum(ResultadoTurno, "resultado_turno", length=30), default=ResultadoTurno.EN_CURSO
    )
    transcript: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    conversacion: Mapped[Conversacion] = relationship(back_populates="turnos")
    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="turno", order_by="ToolCall.id"
    )


class ToolCall(CreatedAtMixin, Base):
    """One tool invocation by the agent: what it asked for, what it got, and how long it took."""

    __tablename__ = "tool_call"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversacion.id", ondelete="CASCADE"), index=True
    )
    turno_id: Mapped[int | None] = mapped_column(
        ForeignKey("turno_agente.id", ondelete="CASCADE"), index=True
    )
    paso: Mapped[int] = mapped_column(Integer, default=0)
    nombre: Mapped[str] = mapped_column(String(60))
    entrada: Mapped[dict[str, Any]] = mapped_column(JSONB)
    salida: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resultado: Mapped[ResultadoHerramienta] = mapped_column(
        str_enum(ResultadoHerramienta, "resultado_herramienta", length=30),
        default=ResultadoHerramienta.OK,
    )
    error: Mapped[str | None] = mapped_column(Text)
    # True when a backend guardrail rejected the call (not a crash: an intended "no").
    bloqueada: Mapped[bool] = mapped_column(Boolean, default=False)
    latencia_ms: Mapped[int] = mapped_column(Integer, default=0)

    conversacion: Mapped[Conversacion] = relationship(back_populates="tool_calls")
    turno: Mapped[TurnoAgente | None] = relationship(back_populates="tool_calls")
