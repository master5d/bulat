"""lab token kind (plan 42)

Revision ID: 0019
Revises: 0018
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_OWNER_0005 = (
    "(kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL) "
    "OR (kind = 'agent' AND user_id IS NULL AND agent_name IS NOT NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL) "
    "OR (kind = 'worker' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NOT NULL AND section_id IS NULL AND label IS NULL) "
    "OR (kind = 'tablet' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NOT NULL AND label IS NOT NULL)"
)
_OWNER_LAB = (
    _OWNER_0005
    + " OR (kind = 'lab' AND user_id IS NULL AND agent_name IS NOT NULL AND worker_id IS NULL AND section_id IS NULL"
    " AND label IS NULL AND expires_at IS NULL)"
)


def _replace(owner: str, expires: str) -> None:
    op.drop_constraint(op.f("ck_api_tokens_owner"), "api_tokens", type_="check")
    op.drop_constraint(op.f("ck_api_tokens_expires"), "api_tokens", type_="check")
    op.create_check_constraint(op.f("ck_api_tokens_owner"), "api_tokens", owner)
    op.create_check_constraint(op.f("ck_api_tokens_expires"), "api_tokens", expires)


def upgrade() -> None:
    # Вид токена — строка без CHECK на значения (native_enum=False): новый вид вводят только ограничения владельца.
    _replace(_OWNER_LAB, "kind IN ('agent', 'lab') OR expires_at IS NOT NULL")


def downgrade() -> None:
    # До 0019 вида lab нет: токены лаборатории снимаются, иначе прежние ограничения не встанут.
    op.execute("DELETE FROM api_tokens WHERE kind = 'lab'")
    _replace(_OWNER_0005, "kind = 'agent' OR expires_at IS NOT NULL")
