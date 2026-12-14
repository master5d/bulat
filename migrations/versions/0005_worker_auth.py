"""worker auth

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # api_tokens columns
    op.add_column('api_tokens', sa.Column('worker_id', sa.UUID(), nullable=True))
    op.add_column('api_tokens', sa.Column('section_id', sa.UUID(), nullable=True))
    op.add_column('api_tokens', sa.Column('label', sa.String(length=64), nullable=True))
    
    op.create_foreign_key(op.f('fk_api_tokens_worker_id_workers'), 'api_tokens', 'workers', ['worker_id'], ['id'])
    op.create_foreign_key(op.f('fk_api_tokens_section_id_sections'), 'api_tokens', 'sections', ['section_id'], ['id'])

    op.drop_constraint(op.f('ck_api_tokens_owner'), 'api_tokens', type_='check')
    op.drop_constraint(op.f('ck_api_tokens_human_expires'), 'api_tokens', type_='check')
    
    op.create_check_constraint(
        op.f('ck_api_tokens_owner'),
        'api_tokens',
        "(kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL) "
        "OR (kind = 'agent' AND user_id IS NULL AND agent_name IS NOT NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL) "
        "OR (kind = 'worker' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NOT NULL AND section_id IS NULL AND label IS NULL) "
        "OR (kind = 'tablet' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NOT NULL AND label IS NOT NULL)"
    )
    op.create_check_constraint(
        op.f('ck_api_tokens_expires'),
        'api_tokens',
        "kind = 'agent' OR expires_at IS NOT NULL"
    )
    op.create_check_constraint(
        op.f('ck_api_tokens_label_length'),
        'api_tokens',
        "label IS NULL OR length(label) BETWEEN 1 AND 64"
    )

    # worker_credentials table
    op.create_table('worker_credentials',
        sa.Column('worker_id', sa.UUID(), nullable=False),
        sa.Column('badge_hash', sa.String(length=64), nullable=True),
        sa.Column('badge_issued_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pin_hash', sa.String(length=255), nullable=True),
        sa.Column('pin_set_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pin_failures', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
        sa.Column('pin_locked_until', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name=op.f('fk_worker_credentials_worker_id_workers')),
        sa.PrimaryKeyConstraint('worker_id', name=op.f('pk_worker_credentials')),
        sa.UniqueConstraint('badge_hash', name=op.f('uq_worker_credentials_badge_hash')),
        sa.CheckConstraint('(badge_hash IS NULL) = (badge_issued_at IS NULL)', name=op.f('ck_worker_credentials_badge_pair')),
        sa.CheckConstraint('(pin_hash IS NULL) = (pin_set_at IS NULL)', name=op.f('ck_worker_credentials_pin_pair')),
        sa.CheckConstraint('pin_failures >= 0', name=op.f('ck_worker_credentials_pin_failures_nonneg'))
    )

def downgrade() -> None:
    op.drop_table('worker_credentials')
    
    # Delete new token kinds before re-adding old constraints
    op.execute("DELETE FROM api_tokens WHERE kind IN ('worker', 'tablet')")

    op.drop_constraint(op.f('ck_api_tokens_label_length'), 'api_tokens', type_='check')
    op.drop_constraint(op.f('ck_api_tokens_expires'), 'api_tokens', type_='check')
    op.drop_constraint(op.f('ck_api_tokens_owner'), 'api_tokens', type_='check')
    
    op.create_check_constraint(op.f('ck_api_tokens_human_expires'), 'api_tokens', "kind <> 'human' OR expires_at IS NOT NULL")
    op.create_check_constraint(
        op.f('ck_api_tokens_owner'),
        'api_tokens',
        "(kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL) OR (kind = 'agent' AND user_id IS NULL AND agent_name IS NOT NULL)"
    )
    
    op.drop_constraint(op.f('fk_api_tokens_section_id_sections'), 'api_tokens', type_='foreignkey')
    op.drop_constraint(op.f('fk_api_tokens_worker_id_workers'), 'api_tokens', type_='foreignkey')
    op.drop_column('api_tokens', 'label')
    op.drop_column('api_tokens', 'section_id')
    op.drop_column('api_tokens', 'worker_id')
