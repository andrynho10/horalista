"""usage counters (public demo and login limits)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01 00:04:53.000043
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contador_uso",
        sa.Column("clave", sa.String(length=120), nullable=False),
        sa.Column("ventana", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cuenta", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("clave", "ventana", name=op.f("pk_contador_uso")),
    )


def downgrade() -> None:
    op.drop_table("contador_uso")
