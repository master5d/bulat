"""requisites on legal_entities and counterparties and offers table (plan 24)

Revision ID: 0015
Revises: 0014
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "legal_entities",
        sa.Column(
            "requisites",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "counterparties",
        sa.Column(
            "requisites",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        "offers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("inquiry_id", sa.UUID(), nullable=False),
        sa.Column("legal_entity_id", sa.UUID(), nullable=False),
        sa.Column("counterparty_id", sa.UUID(), nullable=True),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "issued", "sent", "accepted", "declined", "replaced",
                    name="offerstatus", native_enum=False, length=16),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("price_net", sa.Numeric(14, 2), nullable=True),
        sa.Column("vat_rate", sa.Numeric(6, 4), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("lead_time", sa.Text(), nullable=True),
        sa.Column("payment_terms", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("issued_by", sa.String(128), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offers")),
        sa.ForeignKeyConstraint(["inquiry_id"], ["inquiries.id"], name=op.f("fk_offers_inquiry_id_inquiries")),
        sa.ForeignKeyConstraint(["legal_entity_id"], ["legal_entities.id"],
                                name=op.f("fk_offers_legal_entity_id_legal_entities")),
        sa.ForeignKeyConstraint(["counterparty_id"], ["counterparties.id"],
                                name=op.f("fk_offers_counterparty_id_counterparties")),
        sa.UniqueConstraint("legal_entity_id", "number", "version", name=op.f("uq_offers_legal_entity_id")),
        sa.UniqueConstraint("inquiry_id", "version", name=op.f("uq_offers_inquiry_id")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_offers_version_positive")),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_offers_revision_positive")),
        sa.CheckConstraint(
            "status IN ('draft', 'issued', 'sent', 'accepted', 'declined', 'replaced')",
            name=op.f("ck_offers_status_known"),
        ),
        sa.CheckConstraint(
            "price_net IS NULL OR (price_net >= 0 AND price_net <> 'NaN')",
            name=op.f("ck_offers_price_nonnegative"),
        ),
        sa.CheckConstraint(
            "vat_rate IS NULL OR (vat_rate >= 0 AND vat_rate <= 1 AND vat_rate <> 'NaN')",
            name=op.f("ck_offers_vat_rate_range"),
        ),
        sa.CheckConstraint(
            "status = 'draft' OR (issued_by IS NOT NULL AND issued_at IS NOT NULL"
            " AND price_net IS NOT NULL AND vat_rate IS NOT NULL)",
            name=op.f("ck_offers_issued_fields_present"),
        ),
    )
    op.create_index(
        "uq_offers_draft", "offers", ["inquiry_id"], unique=True, postgresql_where=sa.text("status = 'draft'"),
    )


def downgrade() -> None:
    op.drop_index("uq_offers_draft", table_name="offers")
    op.drop_table("offers")
    op.drop_column("counterparties", "requisites")
    op.drop_column("legal_entities", "requisites")
