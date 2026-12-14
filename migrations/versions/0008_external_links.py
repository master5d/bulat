"""external_links: mapping local entities to Kontur.Elba objects (D8)

Revision ID: 0008
Revises: 0007
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_links",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("system", sa.String(32), server_default="elba", nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("local_id", sa.UUID(), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("organization_id", sa.String(128), nullable=True),
        sa.Column("number", sa.String(64), nullable=True),
        sa.Column("status", sa.String(32), nullable=True),
        sa.Column("paid", sa.Numeric(14, 2), nullable=True),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("system IN ('elba')", name=op.f("ck_external_links_system_known")),
        sa.CheckConstraint(
            "kind IN ('organization', 'contractor', 'bill', 'act', 'upd')",
            name=op.f("ck_external_links_kind_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_links")),
        sa.UniqueConstraint("system", "kind", "local_id", "organization_id", name=op.f("uq_external_links_system")),
    )


def downgrade() -> None:
    op.drop_table("external_links")
