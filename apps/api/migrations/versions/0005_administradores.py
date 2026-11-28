"""admin users

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28 15:08:37.497642
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "administrador",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("negocio_id", sa.Integer(), nullable=False),
        sa.Column("usuario", sa.String(length=60), nullable=False),
        sa.Column("password_hash", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name=op.f("fk_administrador_negocio_id_negocio"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_administrador")),
        sa.UniqueConstraint("usuario", name=op.f("uq_administrador_usuario")),
    )
    op.create_index(op.f("ix_administrador_negocio_id"), "administrador", ["negocio_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_administrador_negocio_id"), table_name="administrador")
    op.drop_table("administrador")
