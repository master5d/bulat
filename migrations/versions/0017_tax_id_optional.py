"""tax_id of counterparties and legal entities becomes optional (plan 40)

Revision ID: 0017
Revises: 0016
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("counterparties", "legal_entities")


def upgrade() -> None:
    for table in _TABLES:
        op.alter_column(table, "tax_id", existing_type=sa.String(12), nullable=True)


def downgrade() -> None:
    conn = op.get_bind()
    for table in _TABLES:
        empty = conn.execute(sa.text(f"SELECT count(*) FROM {table} WHERE tax_id IS NULL")).scalar_one()
        if empty:
            raise RuntimeError(
                f"downgrade 0017: в {table} {empty} записей без ИНН (tax_id IS NULL); "
                "заполните ИНН или удалите записи, затем повторите откат"
            )
    for table in _TABLES:
        op.alter_column(table, "tax_id", existing_type=sa.String(12), nullable=False)
