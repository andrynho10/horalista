"""The business catalogue: businesses, services, professionals and their weekly schedules."""

from datetime import time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Table,
    Text,
    Time,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import Base, CreatedAtMixin

# Many-to-many: which professional can perform which service.
profesional_servicio = Table(
    "profesional_servicio",
    Base.metadata,
    Column("profesional_id", ForeignKey("profesional.id", ondelete="CASCADE"), primary_key=True),
    Column("servicio_id", ForeignKey("servicio.id", ondelete="CASCADE"), primary_key=True),
)


class Negocio(CreatedAtMixin, Base):
    __tablename__ = "negocio"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    nombre: Mapped[str] = mapped_column(String(120))
    rubro: Mapped[str] = mapped_column(String(60))
    direccion: Mapped[str] = mapped_column(String(200))
    comuna: Mapped[str] = mapped_column(String(60))
    telefono: Mapped[str] = mapped_column(String(20))

    servicios: Mapped[list["Servicio"]] = relationship(back_populates="negocio")
    profesionales: Mapped[list["Profesional"]] = relationship(back_populates="negocio")


class Servicio(Base):
    __tablename__ = "servicio"
    __table_args__ = (
        CheckConstraint("duracion_min > 0", name="duracion_positiva"),
        CheckConstraint("precio_clp >= 0", name="precio_no_negativo"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    nombre: Mapped[str] = mapped_column(String(120))
    descripcion: Mapped[str] = mapped_column(Text, default="")
    duracion_min: Mapped[int] = mapped_column(Integer)
    precio_clp: Mapped[int] = mapped_column(Integer)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    negocio: Mapped[Negocio] = relationship(back_populates="servicios")
    profesionales: Mapped[list["Profesional"]] = relationship(
        secondary=profesional_servicio, back_populates="servicios"
    )


class Profesional(Base):
    __tablename__ = "profesional"

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    nombre: Mapped[str] = mapped_column(String(120))
    especialidad: Mapped[str] = mapped_column(String(120), default="")
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    negocio: Mapped[Negocio] = relationship(back_populates="profesionales")
    servicios: Mapped[list[Servicio]] = relationship(
        secondary=profesional_servicio, back_populates="profesionales"
    )
    horarios: Mapped[list["Horario"]] = relationship(
        back_populates="profesional", cascade="all, delete-orphan"
    )


class Horario(Base):
    """A working block in local time, e.g. Tuesday 10:00-14:00. A day may have several blocks
    (that is how lunch breaks are modelled)."""

    __tablename__ = "horario"
    __table_args__ = (
        CheckConstraint("dia_semana BETWEEN 0 AND 6", name="dia_valido"),
        CheckConstraint("hora_fin > hora_inicio", name="rango_valido"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    profesional_id: Mapped[int] = mapped_column(
        ForeignKey("profesional.id", ondelete="CASCADE"), index=True
    )
    # 0 = Monday ... 6 = Sunday, same as Python's date.weekday().
    dia_semana: Mapped[int] = mapped_column(SmallInteger)
    # Local wall-clock time in America/Santiago (no timezone on purpose: "10:00" stays 10:00
    # across daylight-saving changes).
    hora_inicio: Mapped[time] = mapped_column(Time)
    hora_fin: Mapped[time] = mapped_column(Time)

    profesional: Mapped[Profesional] = relationship(back_populates="horarios")
