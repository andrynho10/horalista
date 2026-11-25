"""Conversations, their messages and the trace of every tool call the agent made."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import (
    Base,
    Canal,
    CreatedAtMixin,
    EstadoConversacion,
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
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    mensajes: Mapped[list["Mensaje"]] = relationship(
        back_populates="conversacion", order_by="Mensaje.id", cascade="all, delete-orphan"
    )
    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="conversacion", order_by="ToolCall.id", cascade="all, delete-orphan"
    )


class Mensaje(CreatedAtMixin, Base):
    __tablename__ = "mensaje"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversacion.id", ondelete="CASCADE"), index=True
    )
    rol: Mapped[RolMensaje] = mapped_column(str_enum(RolMensaje, "rol_mensaje"))
    contenido: Mapped[str] = mapped_column(Text)

    conversacion: Mapped[Conversacion] = relationship(back_populates="mensajes")


class ToolCall(CreatedAtMixin, Base):
    """One tool invocation by the agent: what it asked for, what it got, and how long it took."""

    __tablename__ = "tool_call"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversacion.id", ondelete="CASCADE"), index=True
    )
    nombre: Mapped[str] = mapped_column(String(60))
    entrada: Mapped[dict[str, Any]] = mapped_column(JSONB)
    salida: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    # True when a backend guardrail rejected the call (not a crash: an intended "no").
    bloqueada: Mapped[bool] = mapped_column(Boolean, default=False)
    latencia_ms: Mapped[int] = mapped_column(Integer, default=0)

    conversacion: Mapped[Conversacion] = relationship(back_populates="tool_calls")
