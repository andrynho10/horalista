"""faq embeddings

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28 12:27:10.992464
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Autogenerate does not create extensions. The pgvector/pgvector image ships it; managed
    # Postgres (Neon, Supabase) allows it too.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column(
        "fragmento",
        sa.Column("seccion", sa.String(length=200), server_default="", nullable=False),
    )
    op.add_column("fragmento", sa.Column("embedding", Vector(dim=384), nullable=True))
    op.add_column("fragmento", sa.Column("embedding_modelo", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("fragmento", "embedding_modelo")
    op.drop_column("fragmento", "embedding")
    op.drop_column("fragmento", "seccion")
    op.execute("DROP EXTENSION IF EXISTS vector")
