"""money accounts, statements, operations, allocations and invoices

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _enum(cls_name, *values):
    return sa.Enum(*values, name=cls_name, native_enum=False, length=16)


def upgrade() -> None:
    op.create_table(
        "money_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("kind", _enum("accountkind", "bank", "cash"), nullable=False),
        sa.Column("legal_entity_id", sa.UUID(), nullable=True),
        sa.Column("number", sa.String(34), nullable=True),
        sa.Column("bank_code", sa.String(16), nullable=True),
        sa.Column("opened_on", sa.Date(), nullable=True),
        sa.Column("closed_on", sa.Date(), nullable=True),
        sa.CheckConstraint("kind <> 'bank' OR (legal_entity_id IS NOT NULL AND number IS NOT NULL)", name=op.f("ck_money_accounts_bank_requires_entity_and_number")),
        sa.CheckConstraint("closed_on IS NULL OR opened_on IS NULL OR closed_on >= opened_on", name=op.f("ck_money_accounts_account_dates")),
        sa.ForeignKeyConstraint(["legal_entity_id"], ["legal_entities.id"], name=op.f("fk_money_accounts_legal_entity_id_legal_entities")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_money_accounts")),
        sa.UniqueConstraint("number", name=op.f("uq_money_accounts_number")),
    )
    op.create_table(
        "money_statements",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("source_doc", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("period_end >= period_start", name=op.f("ck_money_statements_statement_period")),
        sa.ForeignKeyConstraint(["account_id"], ["money_accounts.id"], name=op.f("fk_money_statements_account_id_money_accounts")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_money_statements")),
    )
    op.create_table(
        "invoices",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("legal_entity_id", sa.UUID(), nullable=False),
        sa.Column("counterparty_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("payment_stage_id", sa.UUID(), nullable=True),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("vat_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", _enum("invoicestatus", "draft", "issued", "cancelled"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_invoices_amount_positive")),
        sa.CheckConstraint("vat_amount >= 0 AND vat_amount <= amount", name=op.f("ck_invoices_vat_within_amount")),
        sa.ForeignKeyConstraint(["legal_entity_id"], ["legal_entities.id"], name=op.f("fk_invoices_legal_entity_id_legal_entities")),
        sa.ForeignKeyConstraint(["counterparty_id"], ["counterparties.id"], name=op.f("fk_invoices_counterparty_id_counterparties")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_invoices_order_id_orders")),
        sa.ForeignKeyConstraint(["payment_stage_id"], ["payment_stages.id"], name=op.f("fk_invoices_payment_stage_id_payment_stages")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoices")),
        sa.UniqueConstraint("legal_entity_id", "number", name=op.f("uq_invoices_legal_entity_id")),
    )
    op.create_index("uq_invoices_active_stage", "invoices", ["payment_stage_id"], unique=True, postgresql_where=sa.text("payment_stage_id IS NOT NULL AND status <> 'cancelled'"))
    op.create_table(
        "money_operations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("statement_id", sa.UUID(), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("direction", _enum("moneydirection", "in", "out"), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("vat_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("counterparty_name", sa.String(255), nullable=True),
        sa.Column("counterparty_tax_id", sa.String(12), nullable=True),
        sa.Column("counterparty_account", sa.String(34), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_money_operations_amount_positive")),
        sa.CheckConstraint("vat_amount IS NULL OR (vat_amount >= 0 AND vat_amount <= amount)", name=op.f("ck_money_operations_vat_within_amount")),
        sa.ForeignKeyConstraint(["account_id"], ["money_accounts.id"], name=op.f("fk_money_operations_account_id_money_accounts")),
        sa.ForeignKeyConstraint(["statement_id"], ["money_statements.id"], name=op.f("fk_money_operations_statement_id_money_statements")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_money_operations")),
        sa.UniqueConstraint("account_id", "external_id", name=op.f("uq_money_operations_account_id")),
    )
    op.create_table(
        "money_allocations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("operation_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("category", _enum("moneycategory", "client_receipt", "salary", "payroll_tax", "materials", "purchased", "subcontract", "logistics", "rent", "utilities", "consumables", "other_operating", "equipment", "loan", "owner", "transfer", "tax"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("invoice_id", sa.UUID(), nullable=True),
        sa.Column("method", _enum("allocationmethod", "rule", "manual", "agent"), nullable=False),
        sa.Column("rule", sa.String(64), nullable=True),
        sa.CheckConstraint("amount > 0", name=op.f("ck_money_allocations_amount_positive")),
        sa.CheckConstraint("invoice_id IS NULL OR (order_id IS NOT NULL AND category = 'client_receipt')", name=op.f("ck_money_allocations_invoice_requires_receipt")),
        sa.CheckConstraint("order_id IS NULL OR category IN ('client_receipt','materials','purchased','subcontract','logistics')", name=op.f("ck_money_allocations_order_category")),
        sa.CheckConstraint("(method = 'rule') = (rule IS NOT NULL)", name=op.f("ck_money_allocations_rule_with_rule_method")),
        sa.ForeignKeyConstraint(["operation_id"], ["money_operations.id"], name=op.f("fk_money_allocations_operation_id_money_operations")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_money_allocations_order_id_orders")),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name=op.f("fk_money_allocations_invoice_id_invoices")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_money_allocations")),
    )
    op.create_table(
        "allocation_rules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("direction", _enum("moneydirection", "in", "out"), nullable=True),
        sa.Column("counterparty_tax_id", sa.String(12), nullable=True),
        sa.Column("purpose_contains", sa.String(255), nullable=True),
        sa.Column("category", _enum("moneycategory", "client_receipt", "salary", "payroll_tax", "materials", "purchased", "subcontract", "logistics", "rent", "utilities", "consumables", "other_operating", "equipment", "loan", "owner", "transfer", "tax"), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("counterparty_tax_id IS NOT NULL OR purpose_contains IS NOT NULL", name=op.f("ck_allocation_rules_rule_has_condition")),
        sa.CheckConstraint("order_id IS NULL OR category IN ('client_receipt','materials','purchased','subcontract','logistics')", name=op.f("ck_allocation_rules_order_category")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_allocation_rules_order_id_orders")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_allocation_rules")),
    )
    op.add_column("order_costs", sa.Column("allocation_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_order_costs_allocation_id_money_allocations"), "order_costs", "money_allocations", ["allocation_id"], ["id"])
    op.create_unique_constraint(op.f("uq_order_costs_allocation_id"), "order_costs", ["allocation_id"])
    op.create_check_constraint(op.f("ck_order_costs_bank_has_allocation"), "order_costs", "(source = 'bank') = (allocation_id IS NOT NULL)")
    op.create_check_constraint(op.f("ck_order_costs_manual_positive"), "order_costs", "source = 'bank' OR amount > 0")
    op.add_column("shop_settings", sa.Column("started_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("shop_settings", "started_on")
    op.drop_constraint(op.f("ck_order_costs_manual_positive"), "order_costs", type_="check")
    op.drop_constraint(op.f("ck_order_costs_bank_has_allocation"), "order_costs", type_="check")
    op.drop_constraint(op.f("uq_order_costs_allocation_id"), "order_costs", type_="unique")
    op.drop_constraint(op.f("fk_order_costs_allocation_id_money_allocations"), "order_costs", type_="foreignkey")
    op.drop_column("order_costs", "allocation_id")
    op.drop_table("allocation_rules")
    op.drop_table("money_allocations")
    op.drop_index("uq_invoices_active_stage", table_name="invoices")
    op.drop_table("money_operations")
    op.drop_table("invoices")
    op.drop_table("money_statements")
    op.drop_table("money_accounts")
