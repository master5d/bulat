"""login lockout

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-05 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('login_failures', sa.SmallInteger(), server_default=sa.text('0'), nullable=False))
    op.add_column('users', sa.Column('login_locked_until', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'login_locked_until')
    op.drop_column('users', 'login_failures')
