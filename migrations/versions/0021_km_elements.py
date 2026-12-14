"""Ведомость элементов КМ и коэффициент отхода металла."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("intake_headers", sa.Column("kind", sa.String(8), nullable=False, server_default="spec"))
    op.create_check_constraint(op.f("ck_intake_headers_kind_known"), "intake_headers", "kind IN ('spec', 'elements')")
    op.drop_constraint(op.f("pk_intake_headers"), "intake_headers", type_="primary")
    op.create_primary_key(op.f("pk_intake_headers"), "intake_headers", ["header", "kind"])
    op.add_column("inquiries", sa.Column("elements", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("shop_settings", sa.Column("km_waste", sa.Numeric(5, 4), nullable=False, server_default="0.05"))
    op.create_check_constraint(op.f("ck_shop_settings_km_waste_range"), "shop_settings",
                               "km_waste >= 0 AND km_waste <= 0.5")


def downgrade() -> None:
    op.execute("LOCK TABLE inquiries IN ACCESS EXCLUSIVE MODE")
    numbers = op.get_bind().scalars(sa.text(
        "SELECT number FROM inquiries WHERE elements <> '[]'::jsonb ORDER BY number"
    )).all()
    if numbers:
        raise RuntimeError("Откат 0020 удалил бы элементы КМ заявок: " + ", ".join(numbers))
    # В 0019 весь словарь применяется к спецификациям.
    op.execute("DELETE FROM intake_headers WHERE kind = 'elements'")
    op.drop_constraint(op.f("pk_intake_headers"), "intake_headers", type_="primary")
    op.create_primary_key(op.f("pk_intake_headers"), "intake_headers", ["header"])
    op.drop_constraint(op.f("ck_intake_headers_kind_known"), "intake_headers", type_="check")
    op.drop_column("intake_headers", "kind")
    op.drop_constraint(op.f("ck_shop_settings_km_waste_range"), "shop_settings", type_="check")
    op.drop_column("shop_settings", "km_waste")
    op.drop_column("inquiries", "elements")
