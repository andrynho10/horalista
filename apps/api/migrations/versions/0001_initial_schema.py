"""Initial schema: catalogue, agenda, conversations and knowledge base.

Revision ID: 0001
Revises:
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum_check(column: str, values: list[str]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _created_at() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    # btree_gist lets a GiST index mix "=" on integers with "&&" on time ranges,
    # which the no-double-booking EXCLUDE constraint below needs.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "negocio",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(60), nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("rubro", sa.String(60), nullable=False),
        sa.Column("direccion", sa.String(200), nullable=False),
        sa.Column("comuna", sa.String(60), nullable=False),
        sa.Column("telefono", sa.String(20), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_negocio"),
        sa.UniqueConstraint("slug", name="uq_negocio_slug"),
    )

    op.create_table(
        "servicio",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("descripcion", sa.Text, nullable=False),
        sa.Column("duracion_min", sa.Integer, nullable=False),
        sa.Column("precio_clp", sa.Integer, nullable=False),
        sa.Column("activo", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_servicio"),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name="fk_servicio_negocio_id_negocio",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("duracion_min > 0", name="ck_servicio_duracion_positiva"),
        sa.CheckConstraint("precio_clp >= 0", name="ck_servicio_precio_no_negativo"),
    )
    op.create_index("ix_servicio_negocio_id", "servicio", ["negocio_id"])

    op.create_table(
        "profesional",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("especialidad", sa.String(120), nullable=False),
        sa.Column("activo", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_profesional"),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name="fk_profesional_negocio_id_negocio",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_profesional_negocio_id", "profesional", ["negocio_id"])

    op.create_table(
        "profesional_servicio",
        sa.Column("profesional_id", sa.Integer, nullable=False),
        sa.Column("servicio_id", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("profesional_id", "servicio_id", name="pk_profesional_servicio"),
        sa.ForeignKeyConstraint(
            ["profesional_id"],
            ["profesional.id"],
            name="fk_profesional_servicio_profesional_id_profesional",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["servicio_id"],
            ["servicio.id"],
            name="fk_profesional_servicio_servicio_id_servicio",
            ondelete="CASCADE",
        ),
    )

    op.create_table(
        "horario",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("profesional_id", sa.Integer, nullable=False),
        sa.Column("dia_semana", sa.SmallInteger, nullable=False),
        sa.Column("hora_inicio", sa.Time, nullable=False),
        sa.Column("hora_fin", sa.Time, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_horario"),
        sa.ForeignKeyConstraint(
            ["profesional_id"],
            ["profesional.id"],
            name="fk_horario_profesional_id_profesional",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("dia_semana BETWEEN 0 AND 6", name="ck_horario_dia_valido"),
        sa.CheckConstraint("hora_fin > hora_inicio", name="ck_horario_rango_valido"),
    )
    op.create_index("ix_horario_profesional_id", "horario", ["profesional_id"])

    op.create_table(
        "cliente",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("telefono", sa.String(20), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_cliente"),
        sa.ForeignKeyConstraint(
            ["negocio_id"], ["negocio.id"], name="fk_cliente_negocio_id_negocio", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("negocio_id", "telefono", name="uq_cliente_negocio_telefono"),
        sa.CheckConstraint("telefono ~ '^\\+569[0-9]{8}$'", name="ck_cliente_telefono_chileno"),
    )
    op.create_index("ix_cliente_negocio_id", "cliente", ["negocio_id"])

    op.create_table(
        "conversacion",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("cliente_id", sa.Integer, nullable=True),
        sa.Column("canal", sa.String(20), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("motivo_escalamiento", sa.Text, nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_conversacion"),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name="fk_conversacion_negocio_id_negocio",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"],
            ["cliente.id"],
            name="fk_conversacion_cliente_id_cliente",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(_enum_check("canal", ["web", "mcp"]), name="ck_conversacion_canal"),
        sa.CheckConstraint(
            _enum_check("estado", ["activa", "escalada", "cerrada"]),
            name="ck_conversacion_estado_conversacion",
        ),
    )
    op.create_index("ix_conversacion_negocio_id", "conversacion", ["negocio_id"])

    op.create_table(
        "reserva",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("servicio_id", sa.Integer, nullable=False),
        sa.Column("profesional_id", sa.Integer, nullable=False),
        sa.Column("cliente_id", sa.Integer, nullable=False),
        sa.Column("inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin", sa.DateTime(timezone=True), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("origen", sa.String(20), nullable=False),
        sa.Column("cancelada_en", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_reserva"),
        sa.ForeignKeyConstraint(
            ["negocio_id"], ["negocio.id"], name="fk_reserva_negocio_id_negocio", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["servicio_id"], ["servicio.id"], name="fk_reserva_servicio_id_servicio"
        ),
        sa.ForeignKeyConstraint(
            ["profesional_id"], ["profesional.id"], name="fk_reserva_profesional_id_profesional"
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"], ["cliente.id"], name="fk_reserva_cliente_id_cliente"
        ),
        sa.CheckConstraint("fin > inicio", name="ck_reserva_rango_valido"),
        sa.CheckConstraint(
            _enum_check("estado", ["confirmada", "cancelada"]), name="ck_reserva_estado_reserva"
        ),
        sa.CheckConstraint(
            _enum_check("origen", ["agente", "admin", "mcp", "seed"]),
            name="ck_reserva_origen_reserva",
        ),
    )
    op.create_index("ix_reserva_negocio_id", "reserva", ["negocio_id"])
    op.create_index("ix_reserva_profesional_id", "reserva", ["profesional_id"])
    op.create_index("ix_reserva_cliente_id", "reserva", ["cliente_id"])
    # The core guardrail at the database level: no two confirmed bookings of the same
    # professional may overlap. '[)' = half-open range, so 10:00-10:30 and 10:30-11:00 fit.
    op.execute(
        """
        ALTER TABLE reserva ADD CONSTRAINT reserva_sin_solape
        EXCLUDE USING gist (
            profesional_id WITH =,
            tstzrange(inicio, fin, '[)') WITH &&
        ) WHERE (estado = 'confirmada')
        """
    )

    op.create_table(
        "accion_propuesta",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("conversacion_id", sa.Uuid, nullable=True),
        sa.Column("tipo", sa.String(60), nullable=False),
        sa.Column("parametros", postgresql.JSONB, nullable=False),
        sa.Column("motivo", sa.Text, nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("resultado", postgresql.JSONB, nullable=True),
        sa.Column("resuelta_en", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_accion_propuesta"),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name="fk_accion_propuesta_negocio_id_negocio",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conversacion_id"],
            ["conversacion.id"],
            name="fk_accion_propuesta_conversacion_id_conversacion",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            _enum_check("estado", ["pendiente", "aprobada", "rechazada"]),
            name="ck_accion_propuesta_estado_accion",
        ),
    )
    op.create_index("ix_accion_propuesta_negocio_id", "accion_propuesta", ["negocio_id"])
    op.create_index("ix_accion_propuesta_estado", "accion_propuesta", ["estado"])

    op.create_table(
        "mensaje",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("conversacion_id", sa.Uuid, nullable=False),
        sa.Column("rol", sa.String(20), nullable=False),
        sa.Column("contenido", sa.Text, nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_mensaje"),
        sa.ForeignKeyConstraint(
            ["conversacion_id"],
            ["conversacion.id"],
            name="fk_mensaje_conversacion_id_conversacion",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            _enum_check("rol", ["usuario", "asistente"]), name="ck_mensaje_rol_mensaje"
        ),
    )
    op.create_index("ix_mensaje_conversacion_id", "mensaje", ["conversacion_id"])

    op.create_table(
        "tool_call",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("conversacion_id", sa.Uuid, nullable=False),
        sa.Column("nombre", sa.String(60), nullable=False),
        sa.Column("entrada", postgresql.JSONB, nullable=False),
        sa.Column("salida", postgresql.JSONB, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("bloqueada", sa.Boolean, nullable=False),
        sa.Column("latencia_ms", sa.Integer, nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_tool_call"),
        sa.ForeignKeyConstraint(
            ["conversacion_id"],
            ["conversacion.id"],
            name="fk_tool_call_conversacion_id_conversacion",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_tool_call_conversacion_id", "tool_call", ["conversacion_id"])

    op.create_table(
        "documento",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("negocio_id", sa.Integer, nullable=False),
        sa.Column("titulo", sa.String(200), nullable=False),
        sa.Column("fuente", sa.String(200), nullable=False),
        sa.Column("contenido", sa.Text, nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_documento"),
        sa.ForeignKeyConstraint(
            ["negocio_id"],
            ["negocio.id"],
            name="fk_documento_negocio_id_negocio",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("negocio_id", "fuente", name="uq_documento_fuente"),
    )
    op.create_index("ix_documento_negocio_id", "documento", ["negocio_id"])

    op.create_table(
        "fragmento",
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("documento_id", sa.Integer, nullable=False),
        sa.Column("orden", sa.Integer, nullable=False),
        sa.Column("contenido", sa.Text, nullable=False),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR,
            sa.Computed("to_tsvector('spanish', contenido)", persisted=True),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_fragmento"),
        sa.ForeignKeyConstraint(
            ["documento_id"],
            ["documento.id"],
            name="fk_fragmento_documento_id_documento",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_fragmento_documento_id", "fragmento", ["documento_id"])
    op.create_index("ix_fragmento_tsv", "fragmento", ["tsv"], postgresql_using="gin")


def downgrade() -> None:
    for table in (
        "fragmento",
        "documento",
        "tool_call",
        "mensaje",
        "accion_propuesta",
        "reserva",
        "conversacion",
        "cliente",
        "horario",
        "profesional_servicio",
        "profesional",
        "servicio",
        "negocio",
    ):
        op.drop_table(table)
