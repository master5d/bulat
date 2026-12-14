"""order material lines and movements ledger (plan 51)

Revision ID: 0021
Revises: 0020
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "order_material_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("material_name", sa.String(255), nullable=False),
        sa.Column(
            "unit",
            sa.Enum("kg", "m", name="materialunit", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.Enum("client", "stock", name="materialsource", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("need", sa.Numeric(14, 3), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_material_lines")),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="CASCADE", name=op.f("fk_order_material_lines_order_id_orders"),
        ),
        sa.UniqueConstraint("order_id", "position", name=op.f("uq_order_material_lines_order_id")),
        sa.CheckConstraint("need >= 0", name=op.f("ck_order_material_lines_need_nonnegative")),
        sa.CheckConstraint("unit IN ('kg', 'm')", name=op.f("ck_order_material_lines_unit_known")),
        sa.CheckConstraint("source IN ('client', 'stock')", name=op.f("ck_order_material_lines_source_known")),
    )
    op.create_table(
        "order_material_movements",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("line_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("issue", "use", "return", name="movementkind", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("moved_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_material_movements")),
        sa.ForeignKeyConstraint(
            ["line_id"],
            ["order_material_lines.id"],
            name=op.f("fk_order_material_movements_line_id_order_material_lines"),
        ),
        sa.CheckConstraint("qty > 0", name=op.f("ck_order_material_movements_qty_positive")),
        sa.CheckConstraint("kind IN ('issue', 'use', 'return')", name=op.f("ck_order_material_movements_kind_known")),
    )
    op.create_index(
        "ix_order_material_movements_line_id_moved_on_created_at",
        "order_material_movements",
        ["line_id", "moved_on", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_order_material_movements_line_id_moved_on_created_at", table_name="order_material_movements")
    op.drop_table("order_material_movements")
    op.drop_table("order_material_lines")
