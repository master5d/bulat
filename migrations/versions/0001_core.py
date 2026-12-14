"""core schema and append-only journal

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('cost_coefficients',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('payroll_charges', sa.Numeric(precision=6, scale=4), nullable=False),
    sa.Column('overhead', sa.Numeric(precision=6, scale=4), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cost_coefficients')),
    sa.UniqueConstraint('valid_from', name=op.f('uq_cost_coefficients_valid_from'))
    )
    op.create_table('counterparties',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('tax_id', sa.String(length=12), nullable=False),
    sa.Column('tax_branch_code', sa.String(length=9), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_counterparties'))
    )
    op.create_table('holidays',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.PrimaryKeyConstraint('day', name=op.f('pk_holidays'))
    )
    op.create_table('journal',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('actor', sa.String(length=255), nullable=False),
    sa.Column('action', sa.String(length=255), nullable=False),
    sa.Column('entity', sa.String(length=255), nullable=False),
    sa.Column('entity_id', sa.String(length=255), nullable=False),
    sa.Column('before', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('after', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('source_doc', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_journal'))
    )
    op.create_table('legal_entities',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('tax_id', sa.String(length=12), nullable=False),
    sa.Column('tax_branch_code', sa.String(length=9), nullable=True),
    sa.Column('vat_mode', sa.String(length=32), nullable=False),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_legal_entities'))
    )
    op.create_table('sections',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('people', sa.Integer(), nullable=False),
    sa.Column('shift_hours', sa.Numeric(precision=4, scale=2), nullable=False),
    sa.Column('workdays_mask', sa.Integer(), nullable=False),
    sa.Column('auto_approve', sa.Boolean(), nullable=False),
    sa.Column('planned_rate', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.CheckConstraint('people >= 0', name=op.f('ck_sections_section_people_nonnegative')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sections')),
    sa.UniqueConstraint('name', name=op.f('uq_sections_name'))
    )
    op.create_table('shop_settings',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('country', sa.String(length=2), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('unpaid_breaks', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_shop_settings_shop_settings_singleton')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_shop_settings'))
    )
    op.create_table('orders',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('number', sa.String(length=32), nullable=False),
    sa.Column('legal_entity_id', sa.UUID(), nullable=False),
    sa.Column('counterparty_id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('mass_t', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('price_net', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('vat_rate', sa.Numeric(precision=5, scale=4), nullable=False),
    sa.Column('status', sa.Enum('draft', 'active', 'closed', name='orderstatus', native_enum=False, length=16), nullable=False),
    sa.Column('estimate_date', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['counterparty_id'], ['counterparties.id'], name=op.f('fk_orders_counterparty_id_counterparties')),
    sa.ForeignKeyConstraint(['legal_entity_id'], ['legal_entities.id'], name=op.f('fk_orders_legal_entity_id_legal_entities')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_orders')),
    sa.UniqueConstraint('number', name=op.f('uq_orders_number'))
    )
    op.create_table('piece_rates',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('section_id', sa.UUID(), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('unit', sa.String(length=16), nullable=False),
    sa.Column('rate', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['section_id'], ['sections.id'], name=op.f('fk_piece_rates_section_id_sections')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_piece_rates')),
    sa.UniqueConstraint('section_id', 'valid_from', name=op.f('uq_piece_rates_section_id'))
    )
    op.create_table('workers',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('full_name', sa.String(length=255), nullable=False),
    sa.Column('personnel_no', sa.String(length=32), nullable=False),
    sa.Column('section_id', sa.UUID(), nullable=False),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['section_id'], ['sections.id'], name=op.f('fk_workers_section_id_sections')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workers')),
    sa.UniqueConstraint('personnel_no', name=op.f('uq_workers_personnel_no'))
    )
    op.create_table('order_cost_lines',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Enum('materials', 'purchased', 'subcontract', 'logistics', name='costkind', native_enum=False, length=16), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_order_cost_lines_order_id_orders')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_cost_lines'))
    )
    op.create_table('order_costs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Enum('materials', 'purchased', 'subcontract', 'logistics', name='costkind', native_enum=False, length=16), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('source', sa.Enum('manual', 'bank', name='costsource', native_enum=False, length=16), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_order_costs_order_id_orders')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_costs'))
    )
    op.create_table('order_sections',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('section_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('norm_hours', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('planned_rate', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('planned_quantity', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('unit', sa.String(length=16), nullable=True),
    sa.Column('planned_start', sa.Date(), nullable=True),
    sa.Column('planned_end', sa.Date(), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_order_sections_order_id_orders')),
    sa.ForeignKeyConstraint(['section_id'], ['sections.id'], name=op.f('fk_order_sections_section_id_sections')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_sections')),
    sa.UniqueConstraint('order_id', 'section_id', name=op.f('uq_order_sections_order_id'))
    )
    op.create_table('pay_rates',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('worker_id', sa.UUID(), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('scheme', sa.Enum('salary', 'hourly', 'piece', name='payscheme', native_enum=False, length=16), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name=op.f('fk_pay_rates_worker_id_workers')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pay_rates')),
    sa.UniqueConstraint('worker_id', 'valid_from', name=op.f('uq_pay_rates_worker_id'))
    )
    op.create_table('payment_stages',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('share', sa.Numeric(precision=5, scale=4), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_payment_stages_order_id_orders')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payment_stages'))
    )
    op.create_table('time_entries',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('worker_id', sa.UUID(), nullable=False),
    sa.Column('order_id', sa.UUID(), nullable=False),
    sa.Column('section_id', sa.UUID(), nullable=False),
    sa.Column('work_date', sa.Date(), nullable=False),
    sa.Column('hours', sa.Numeric(precision=6, scale=2), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('source', sa.Enum('phone', 'tablet', 'master', name='entrysource', native_enum=False, length=16), nullable=False),
    sa.Column('status', sa.Enum('pending', 'approved', 'rejected', name='entrystatus', native_enum=False, length=16), nullable=False),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(started_at IS NULL) = (ended_at IS NULL)', name=op.f('ck_time_entries_time_entry_start_end_pair')),
    sa.CheckConstraint('hours > 0 OR quantity > 0', name=op.f('ck_time_entries_time_entry_positive_work')),
    sa.ForeignKeyConstraint(['approved_by'], ['workers.id'], name=op.f('fk_time_entries_approved_by_workers')),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_time_entries_order_id_orders')),
    sa.ForeignKeyConstraint(['section_id'], ['sections.id'], name=op.f('fk_time_entries_section_id_sections')),
    sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name=op.f('fk_time_entries_worker_id_workers')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_time_entries'))
    )
    op.execute("""CREATE FUNCTION journal_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'journal is append-only'; END $$;""")
    op.execute("""CREATE TRIGGER journal_no_update_delete BEFORE UPDATE OR DELETE ON journal
  FOR EACH ROW EXECUTE FUNCTION journal_append_only();""")
    op.execute("""CREATE TRIGGER journal_no_truncate BEFORE TRUNCATE ON journal
  FOR EACH STATEMENT EXECUTE FUNCTION journal_append_only();""")


def downgrade() -> None:
    op.execute("DROP TRIGGER journal_no_truncate ON journal")
    op.execute("DROP TRIGGER journal_no_update_delete ON journal")
    op.execute("DROP FUNCTION journal_append_only()")
    op.drop_table('time_entries')
    op.drop_table('payment_stages')
    op.drop_table('pay_rates')
    op.drop_table('order_sections')
    op.drop_table('order_costs')
    op.drop_table('order_cost_lines')
    op.drop_table('workers')
    op.drop_table('piece_rates')
    op.drop_table('orders')
    op.drop_table('shop_settings')
    op.drop_table('sections')
    op.drop_table('legal_entities')
    op.drop_table('journal')
    op.drop_table('holidays')
    op.drop_table('counterparties')
    op.drop_table('cost_coefficients')
