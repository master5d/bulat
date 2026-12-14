"""tonnage tariffs, operations, rates, and inquiries (plan 13)

Revision ID: 0011
Revises: 0010
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "shop_settings",
        sa.Column("load_factor_default", sa.Numeric(6, 4), server_default="1", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_shop_settings_load_factor_default_positive"),
        "shop_settings",
        "load_factor_default > 0 AND load_factor_default <> 'NaN'",
    )
    op.create_table(
        "tonnage_tariffs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("product_type", sa.String(128), nullable=False),
        sa.Column("class_name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("price_per_t", sa.Numeric(14, 2), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tonnage_tariffs")),
        sa.UniqueConstraint("product_type", "class_name", "valid_from", name=op.f("uq_tonnage_tariffs_product_type")),
        sa.CheckConstraint(
            "price_per_t >= 0 AND price_per_t <> 'NaN'",
            name=op.f("ck_tonnage_tariffs_price_per_t_nonnegative"),
        ),
    )
    op.create_table(
        "operations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("mode", sa.Enum("per_load", "per_piece", name="operationmode", native_enum=False, length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operations")),
        sa.UniqueConstraint("name", name=op.f("uq_operations_name")),
        sa.CheckConstraint("mode IN ('per_load', 'per_piece')", name=op.f("ck_operations_mode_known")),
    )
    op.create_table(
        "operation_rates",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("operation_id", sa.UUID(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("hour_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("default_minutes", sa.Numeric(8, 2), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_rates")),
        sa.ForeignKeyConstraint(["operation_id"], ["operations.id"], name=op.f("fk_operation_rates_operation_id_operations")),
        sa.UniqueConstraint("operation_id", "valid_from", name=op.f("uq_operation_rates_operation_id")),
        sa.CheckConstraint(
            "hour_price >= 0 AND hour_price <> 'NaN'",
            name=op.f("ck_operation_rates_hour_price_nonnegative"),
        ),
        sa.CheckConstraint(
            "default_minutes >= 0 AND default_minutes <> 'NaN'",
            name=op.f("ck_operation_rates_default_minutes_nonnegative"),
        ),
    )
    op.create_table(
        "inquiries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("inquiry_date", sa.Date(), nullable=False),
        sa.Column("client_name", sa.String(255), nullable=False),
        sa.Column("counterparty_id", sa.UUID(), nullable=True),
        sa.Column("legal_entity_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("reply_due", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("draft", "review", "confirmed", name="inquirystatus", native_enum=False, length=16),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("load_factor", sa.Numeric(6, 4), server_default="1", nullable=False),
        sa.Column("urgency_factor", sa.Numeric(6, 4), server_default="1", nullable=False),
        sa.Column("positions", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("other_lines", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inquiries")),
        sa.UniqueConstraint("number", name=op.f("uq_inquiries_number")),
        sa.ForeignKeyConstraint(["counterparty_id"], ["counterparties.id"], name=op.f("fk_inquiries_counterparty_id_counterparties")),
        sa.ForeignKeyConstraint(["legal_entity_id"], ["legal_entities.id"], name=op.f("fk_inquiries_legal_entity_id_legal_entities")),
        sa.CheckConstraint("status IN ('draft', 'review', 'confirmed')", name=op.f("ck_inquiries_status_known")),
        sa.CheckConstraint("load_factor > 0 AND load_factor <> 'NaN'", name=op.f("ck_inquiries_load_factor_positive")),
        sa.CheckConstraint("urgency_factor > 0 AND urgency_factor <> 'NaN'", name=op.f("ck_inquiries_urgency_factor_positive")),
    )


def downgrade() -> None:
    op.drop_table("inquiries")
    op.drop_table("operation_rates")
    op.drop_table("operations")
    op.drop_table("tonnage_tariffs")
    op.drop_constraint(op.f("ck_shop_settings_load_factor_default_positive"), "shop_settings", type_="check")
    op.drop_column("shop_settings", "load_factor_default")
