"""Knowledge base for FAQ answers: source documents and the chunks retrieved by search."""

from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import Base, CreatedAtMixin

# Size of the vectors produced by the local embedding model (see conocimiento/embeddings.py).
# Changing the model to one with another size requires a migration.
DIMENSIONES_EMBEDDING = 384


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
    """A chunk of a document (one Markdown section).

    Two ways to find it: a Spanish full-text index that Postgres keeps automatically (generated
    column), and an embedding computed by the application. The embedding is nullable so the
    system still works, with full-text search, when no embedding model is configured.
    """

    __tablename__ = "fragmento"
    __table_args__ = (Index("ix_fragmento_tsv", "tsv", postgresql_using="gin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    documento_id: Mapped[int] = mapped_column(
        ForeignKey("documento.id", ondelete="CASCADE"), index=True
    )
    orden: Mapped[int] = mapped_column(Integer)
    # Heading of the section, e.g. "Cancelaciones". Part of the citation.
    seccion: Mapped[str] = mapped_column(String(200), server_default="")
    contenido: Mapped[str] = mapped_column(Text)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('spanish', contenido)", persisted=True)
    )
    # No ANN index (HNSW/IVFFlat) on purpose: searches are filtered by business and each one has
    # a few dozen chunks, so an exact scan is faster and never misses a result.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONES_EMBEDDING))
    # Which model produced `embedding`: vectors from different models are not comparable.
    embedding_modelo: Mapped[str | None] = mapped_column(String(120))

    documento: Mapped[Documento] = relationship(back_populates="fragmentos")
