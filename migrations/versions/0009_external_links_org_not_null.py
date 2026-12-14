"""external_links.organization_id NOT NULL (plan 9)

0008 already reached an installed demo before this change, so the constraint arrives as its own revision.
Every code path that creates a link fills organization_id; a NULL row would be a bug, and the upgrade fails on it.

Revision ID: 0009
Revises: 0008
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("external_links", "organization_id", existing_type=sa.String(128), nullable=False)


def downgrade() -> None:
    op.alter_column("external_links", "organization_id", existing_type=sa.String(128), nullable=True)
