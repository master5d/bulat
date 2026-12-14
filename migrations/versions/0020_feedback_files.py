"""feedback attachments (plan 44)

Revision ID: 0020
Revises: 0019
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "feedback_files",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("feedback_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("mime", sa.String(32), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback_files")),
        sa.ForeignKeyConstraint(
            ["feedback_id"], ["feedback.id"], name=op.f("fk_feedback_files_feedback_id_feedback"), ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "mime IN ('image/png', 'image/jpeg', 'image/webp', 'application/pdf')",
            name=op.f("ck_feedback_files_mime_known"),
        ),
    )
    op.create_index("ix_feedback_files_feedback_id_uploaded_at", "feedback_files", ["feedback_id", "uploaded_at"])


def downgrade() -> None:
    op.drop_index("ix_feedback_files_feedback_id_uploaded_at", table_name="feedback_files")
    op.drop_table("feedback_files")
