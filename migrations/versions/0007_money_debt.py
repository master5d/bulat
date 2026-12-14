"""money operation line_no and order price/vat checks

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("money_operations", sa.Column("line_no", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.create_check_constraint(op.f("ck_orders_price_nonnegative"), "orders", "price_net >= 0")
    op.create_check_constraint(op.f("ck_orders_vat_rate_range"), "orders", "vat_rate BETWEEN 0 AND 1")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_orders_vat_rate_range"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_price_nonnegative"), "orders", type_="check")
    op.drop_column("money_operations", "line_no")
