"""offer sending, acceptance and decline (plan 25)

Revision ID: 0016
Revises: 0015
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for name in ("sent_at", "accepted_at", "declined_at"):
        op.add_column("offers", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    for name in ("sent_by", "accepted_by", "declined_by"):
        op.add_column("offers", sa.Column(name, sa.String(128), nullable=True))
    for name in ("sent_note", "decline_reason"):
        op.add_column("offers", sa.Column(name, sa.Text(), nullable=True))
    op.add_column("offers", sa.Column("order_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_offers_order_id_orders"), "offers", "orders", ["order_id"], ["id"])
    op.create_unique_constraint("uq_offers_order", "offers", ["order_id"])
    op.create_check_constraint(
        op.f("ck_offers_accepted_fields_present"), "offers",
        "status <> 'accepted' OR (accepted_at IS NOT NULL AND accepted_by IS NOT NULL AND order_id IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_offers_declined_fields_present"), "offers",
        "status <> 'declined' OR (declined_at IS NOT NULL AND declined_by IS NOT NULL"
        " AND decline_reason IS NOT NULL AND btrim(decline_reason) <> '')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_offers_declined_fields_present"), "offers", type_="check")
    op.drop_constraint(op.f("ck_offers_accepted_fields_present"), "offers", type_="check")
    op.drop_constraint("uq_offers_order", "offers", type_="unique")
    op.drop_constraint(op.f("fk_offers_order_id_orders"), "offers", type_="foreignkey")
    for name in ("order_id", "decline_reason", "sent_note", "declined_by", "accepted_by", "sent_by",
                 "declined_at", "accepted_at", "sent_at"):
        op.drop_column("offers", name)
