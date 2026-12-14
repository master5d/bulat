"""Allow CRM import links alongside Elba links.

Revision ID: 0024
Revises: 0023
"""
import sqlalchemy as sa
from alembic import op


revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

_TABLE = "external_links"
_SYSTEM_CHECK = "ck_external_links_system_known"
_KIND_CHECK = "ck_external_links_kind_known"
_INDEX = "uq_external_links_shop_crm_external"
_ELBA_KINDS = "'organization', 'contractor', 'bill', 'act', 'upd'"


def _replace_checks(systems: str, kinds: str) -> None:
    op.drop_constraint(op.f(_SYSTEM_CHECK), _TABLE, type_="check")
    op.drop_constraint(op.f(_KIND_CHECK), _TABLE, type_="check")
    op.create_check_constraint(op.f(_SYSTEM_CHECK), _TABLE, f"system IN ({systems})")
    op.create_check_constraint(op.f(_KIND_CHECK), _TABLE, f"kind IN ({kinds})")


def upgrade() -> None:
    _replace_checks("'elba', 'shop-crm'", f"{_ELBA_KINDS}, 'customer', 'deal', 'material_line'")
    op.create_index(
        _INDEX, _TABLE, ["kind", "external_id", "organization_id"], unique=True,
        postgresql_where=sa.text("system = 'shop-crm'"),
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM external_links WHERE system = 'shop-crm'"))
    op.drop_index(_INDEX, table_name=_TABLE)
    _replace_checks("'elba'", _ELBA_KINDS)
