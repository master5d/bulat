"""inquiry project files, intakes, learned headers and revision counters (plan 17)

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inquiry_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("inquiry_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_by", sa.String(128), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inquiry_files")),
        sa.ForeignKeyConstraint(
            ["inquiry_id"], ["inquiries.id"], name=op.f("fk_inquiry_files_inquiry_id_inquiries"), ondelete="CASCADE",
        ),
    )
    op.create_table(
        "inquiry_intakes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("inquiry_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by", sa.String(128)),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inquiry_intakes")),
        sa.ForeignKeyConstraint(
            ["inquiry_id"], ["inquiries.id"], name=op.f("fk_inquiry_intakes_inquiry_id_inquiries"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_id"], ["inquiry_files.id"], name=op.f("fk_inquiry_intakes_file_id_inquiry_files"), ondelete="CASCADE",
        ),
        sa.CheckConstraint("status IN ('open', 'accepted', 'cancelled')", name=op.f("ck_inquiry_intakes_status_known")),
    )
    op.create_index(
        "uq_inquiry_intakes_open", "inquiry_intakes", ["inquiry_id"], unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_table(
        "intake_headers",
        sa.Column("header", sa.String(128), nullable=False),
        sa.Column("field", sa.String(16), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("header", name=op.f("pk_intake_headers")),
    )
    op.create_table(
        "intake_seq",
        sa.Column("inquiry_id", sa.Uuid(), nullable=False),
        sa.Column("last", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("inquiry_id", name=op.f("pk_intake_seq")),
        sa.ForeignKeyConstraint(
            ["inquiry_id"], ["inquiries.id"], name=op.f("fk_intake_seq_inquiry_id_inquiries"), ondelete="CASCADE",
        ),
        sa.CheckConstraint('"last" >= 0', name=op.f("ck_intake_seq_last_nonnegative")),
    )


def downgrade() -> None:
    op.drop_table("intake_seq")
    op.drop_table("intake_headers")
    op.drop_index("uq_inquiry_intakes_open", table_name="inquiry_intakes")
    op.drop_table("inquiry_intakes")
    op.drop_table("inquiry_files")
