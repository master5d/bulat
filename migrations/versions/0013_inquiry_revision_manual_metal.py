"""inquiry revision and manual metal amount (plan 16)

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inquiries", sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.add_column("inquiries", sa.Column("metal_manual_amount", sa.Numeric(14, 2), nullable=True))
    op.create_check_constraint(op.f("ck_inquiries_revision_positive"), "inquiries", "revision >= 1")
    op.create_check_constraint(
        op.f("ck_inquiries_metal_manual_amount_nonnegative"), "inquiries",
        "metal_manual_amount >= 0 AND metal_manual_amount <> 'NaN'",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_inquiries_metal_manual_amount_nonnegative"), "inquiries", type_="check")
    op.drop_constraint(op.f("ck_inquiries_revision_positive"), "inquiries", type_="check")
    op.drop_column("inquiries", "metal_manual_amount")
    op.drop_column("inquiries", "revision")
