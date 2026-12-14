"""inquiry parts, cutting plans, review and outcomes (plan 14)

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


INQUIRY_CHECKS = (
    ("metal_mode_known", "metal_mode IN ('shop', 'customer')"),
    ("metal_variant_known", "metal_variant IN ('no_splice', 'splice')"),
    (
        "confirmed_all_or_none",
        "(confirmed_by IS NULL AND confirmed_at IS NULL AND confirmed_fingerprint IS NULL)"
        " OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL AND confirmed_fingerprint IS NOT NULL)",
    ),
    (
        "snapshot_required_for_confirmation_or_outcome",
        "((confirmed_by IS NOT NULL OR outcome IS NOT NULL) = (snapshot IS NOT NULL))"
        " AND (snapshot IS NULL OR snapshot <> 'null'::jsonb)",
    ),
    ("outcome_known", "outcome IN ('order', 'client_declined', 'shop_declined')"),
    ("outcome_order_link", "(outcome IS NOT DISTINCT FROM 'order') = (order_id IS NOT NULL)"),
    ("outcome_at_present", "(outcome IS NOT NULL) = (outcome_at IS NOT NULL)"),
)


def upgrade() -> None:
    op.add_column("shop_settings", sa.Column("metal_markup", sa.Numeric(6, 4), server_default="0", nullable=False))
    op.create_check_constraint(
        op.f("ck_shop_settings_metal_markup_nonnegative"),
        "shop_settings",
        "metal_markup >= 0 AND metal_markup <> 'NaN'",
    )

    for column in (
        sa.Column(
            "metal_mode", sa.Enum("shop", "customer", name="metalmode", native_enum=False, length=16),
            server_default="shop", nullable=False,
        ),
        sa.Column("metal_variant", sa.String(16), server_default="no_splice", nullable=False),
        sa.Column("last_edited_by", sa.String(128)),
        sa.Column("submitted_by", sa.String(128)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("confirmed_by", sa.String(128)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_fingerprint", sa.String(64)),
        sa.Column("snapshot", postgresql.JSONB(none_as_null=True)),
        sa.Column(
            "outcome",
            sa.Enum("order", "client_declined", "shop_declined", name="inquiryoutcome", native_enum=False, length=16),
        ),
        sa.Column("outcome_reason", sa.Text()),
        sa.Column("outcome_at", sa.DateTime(timezone=True)),
        sa.Column("order_id", sa.UUID()),
    ):
        op.add_column("inquiries", column)
    op.create_foreign_key(op.f("fk_inquiries_order_id_orders"), "inquiries", "orders", ["order_id"], ["id"])
    for name, condition in INQUIRY_CHECKS:
        op.create_check_constraint(op.f(f"ck_inquiries_{name}"), "inquiries", condition)

    op.create_table(
        "inquiry_parts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("inquiry_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("profile", sa.String(128), nullable=False),
        sa.Column("standard", sa.String(128), nullable=False),
        sa.Column("steel", sa.String(64), nullable=False),
        sa.Column("length_mm", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("weight_kg", sa.Numeric(10, 3), nullable=False),
        sa.Column("marks", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inquiry_parts")),
        sa.ForeignKeyConstraint(
            ["inquiry_id"], ["inquiries.id"], name=op.f("fk_inquiry_parts_inquiry_id_inquiries"), ondelete="CASCADE",
        ),
        sa.UniqueConstraint("inquiry_id", "position", name=op.f("uq_inquiry_parts_inquiry_id")),
        sa.CheckConstraint("length_mm > 0", name=op.f("ck_inquiry_parts_length_positive")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_inquiry_parts_quantity_positive")),
        sa.CheckConstraint(
            "weight_kg >= 0 AND weight_kg <> 'NaN'", name=op.f("ck_inquiry_parts_weight_nonnegative"),
        ),
    )
    op.create_table(
        "inquiry_cutting_plans",
        sa.Column("inquiry_id", sa.UUID(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("inquiry_id", name=op.f("pk_inquiry_cutting_plans")),
        sa.ForeignKeyConstraint(
            ["inquiry_id"], ["inquiries.id"],
            name=op.f("fk_inquiry_cutting_plans_inquiry_id_inquiries"), ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    # The previous application can deserialize staff, which preserves the technologist's office access.
    op.execute("UPDATE users SET role = 'staff' WHERE role = 'technologist'")
    op.drop_table("inquiry_cutting_plans")
    op.drop_table("inquiry_parts")
    for name, _ in INQUIRY_CHECKS:
        op.drop_constraint(op.f(f"ck_inquiries_{name}"), "inquiries", type_="check")
    op.drop_constraint(op.f("fk_inquiries_order_id_orders"), "inquiries", type_="foreignkey")
    for name in (
        "order_id", "outcome_at", "outcome_reason", "outcome", "snapshot", "confirmed_fingerprint",
        "confirmed_at", "confirmed_by", "review_note", "submitted_at", "submitted_by", "last_edited_by",
        "metal_variant", "metal_mode",
    ):
        op.drop_column("inquiries", name)
    op.drop_constraint(op.f("ck_shop_settings_metal_markup_nonnegative"), "shop_settings", type_="check")
    op.drop_column("shop_settings", "metal_markup")
