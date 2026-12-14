"""Order metadata and shop order types."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_types",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("archived", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_types")),
        sa.UniqueConstraint("name", name=op.f("uq_order_types_name")),
        sa.UniqueConstraint("normalized_name", name=op.f("uq_order_types_normalized_name")),
        sa.CheckConstraint("position >= 1", name=op.f("ck_order_types_position_positive")),
    )
    op.add_column("orders", sa.Column("ready_by", sa.Date()))
    op.add_column("orders", sa.Column("responsible_user_id", sa.UUID()))
    op.add_column("orders", sa.Column("order_type_id", sa.UUID()))
    op.create_foreign_key(op.f("fk_orders_responsible_user_id_users"), "orders", "users",
                          ["responsible_user_id"], ["id"])
    op.create_foreign_key(op.f("fk_orders_order_type_id_order_types"), "orders", "order_types",
                          ["order_type_id"], ["id"])


def downgrade() -> None:
    op.drop_column("orders", "order_type_id")
    op.drop_column("orders", "responsible_user_id")
    op.drop_column("orders", "ready_by")
    op.drop_table("order_types")
