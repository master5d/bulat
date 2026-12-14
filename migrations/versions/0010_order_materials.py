"""order parts, cutting plans, shop material rules, and cost line source (plan 11)

Revision ID: 0010
Revises: 0009
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "order_cost_lines",
        sa.Column(
            "source",
            sa.Enum("manual", "bank", "cutting", name="costsource", native_enum=False, length=16),
            server_default="manual",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_order_cost_lines_source_known"),
        "order_cost_lines",
        "source IN ('manual', 'cutting')",
    )
    op.create_index(
        "uq_order_cost_lines_cutting",
        "order_cost_lines",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("source = 'cutting'"),
    )
    op.add_column(
        "shop_settings",
        sa.Column(
            "material_rules",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        "order_parts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("profile", sa.String(128), nullable=False),
        sa.Column("standard", sa.String(128), nullable=False),
        sa.Column("steel", sa.String(64), nullable=False),
        sa.Column("length_mm", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("weight_kg", sa.Numeric(10, 3), nullable=False),
        sa.Column("marks", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("length_mm > 0", name=op.f("ck_order_parts_length_positive")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_order_parts_quantity_positive")),
        sa.CheckConstraint("weight_kg >= 0", name=op.f("ck_order_parts_weight_nonnegative")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE", name=op.f("fk_order_parts_order_id_orders")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_parts")),
        sa.UniqueConstraint("order_id", "position", name=op.f("uq_order_parts_order_id")),
    )
    op.create_table(
        "order_cutting_plans",
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("applied_variant", sa.String(16), nullable=True),
        sa.Column("applied_fingerprint", sa.String(64), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_amount", sa.Numeric(14, 2), nullable=True),
        sa.CheckConstraint(
            "(applied_variant IS NULL AND applied_fingerprint IS NULL AND applied_at IS NULL AND applied_amount IS NULL)"
            " OR (applied_variant IS NOT NULL AND applied_fingerprint IS NOT NULL AND applied_at IS NOT NULL AND applied_amount IS NOT NULL)",
            name=op.f("ck_order_cutting_plans_applied_all_or_none"),
        ),
        sa.CheckConstraint(
            "applied_variant IS NULL OR applied_variant IN ('no_splice', 'splice')",
            name=op.f("ck_order_cutting_plans_applied_variant_known"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            ondelete="CASCADE",
            name=op.f("fk_order_cutting_plans_order_id_orders"),
        ),
        sa.PrimaryKeyConstraint("order_id", name=op.f("pk_order_cutting_plans")),
    )


def downgrade() -> None:
    op.drop_table("order_cutting_plans")
    op.drop_table("order_parts")
    op.drop_column("shop_settings", "material_rules")
    op.drop_index("uq_order_cost_lines_cutting", table_name="order_cost_lines")
    op.drop_constraint(op.f("ck_order_cost_lines_source_known"), "order_cost_lines", type_="check")
    op.drop_column("order_cost_lines", "source")
