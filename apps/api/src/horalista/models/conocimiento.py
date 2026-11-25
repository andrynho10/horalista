"""Knowledge base for FAQ answers: source documents and the chunks retrieved by search."""

from typing import Any

from sqlalchemy import Computed, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import Base, CreatedAtMixin


class Documento(CreatedAtMixin, Base):
    __tablename__ = "documento"
    __table_args__ = (UniqueConstraint("negocio_id", "fuente", name="uq_documento_fuente"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    titulo: Mapped[str] = mapped_column(String(200))
    # Source file name, e.g. "politicas.md". Shown to the customer as the citation.
    fuente: Mapped[str] = mapped_column(String(200))
    contenido: Mapped[str] = mapped_column(Text)

    fragmentos: Mapped[list["Fragmento"]] = relationship(
        back_populates="documento", order_by="Fragmento.orden", cascade="all, delete-orphan"
    )


class Fragmento(Base):
    """A chunk of a document. Postgres keeps a Spanish full-text index of it automatically
    (generated column). The vector embedding column is added in Phase 4."""

    __tablename__ = "fragmento"
    __table_args__ = (Index("ix_fragmento_tsv", "tsv", postgresql_using="gin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    documento_id: Mapped[int] = mapped_column(
        ForeignKey("documento.id", ondelete="CASCADE"), index=True
    )
    orden: Mapped[int] = mapped_column(Integer)
    contenido: Mapped[str] = mapped_column(Text)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('spanish', contenido)", persisted=True)
    )

    documento: Mapped[Documento] = relationship(back_populates="fragmentos")
