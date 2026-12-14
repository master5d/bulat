"""feedback from shop screens (plan 42)

Revision ID: 0018
Revises: 0017
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("kind", sa.Enum("bug", "inconvenience", "idea", name="feedbackkind", native_enum=False, length=16),
                  nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("screen", sa.String(255), nullable=False),
        sa.Column("app", sa.Enum("office", "worker", "master", name="feedbackapp", native_enum=False, length=16),
                  nullable=False),
        sa.Column("author_kind", sa.String(16), nullable=False),
        sa.Column("author", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("status", sa.Enum("new", "in_progress", "done", name="feedbackstatus", native_enum=False, length=16),
                  server_default="new", nullable=False),
        sa.Column("status_note", sa.Text(), nullable=True),
        sa.Column("lab_pulled_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback")),
        sa.CheckConstraint("kind IN ('bug', 'inconvenience', 'idea')", name=op.f("ck_feedback_kind_known")),
        sa.CheckConstraint("app IN ('office', 'worker', 'master')", name=op.f("ck_feedback_app_known")),
        sa.CheckConstraint("status IN ('new', 'in_progress', 'done')", name=op.f("ck_feedback_status_known")),
        sa.CheckConstraint("author_kind IN ('human', 'worker', 'tablet')", name=op.f("ck_feedback_author_kind_known")),
        sa.CheckConstraint("char_length(btrim(text)) BETWEEN 1 AND 4000", name=op.f("ck_feedback_text_length")),
        sa.CheckConstraint("status_note IS NULL OR char_length(status_note) <= 2000",
                           name=op.f("ck_feedback_status_note_length")),
    )
    op.create_index("ix_feedback_status_created_at", "feedback", ["status", "created_at"])
    op.create_index("ix_feedback_created_at_id", "feedback", ["created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_feedback_created_at_id", table_name="feedback")
    op.drop_index("ix_feedback_status_created_at", table_name="feedback")
    op.drop_table("feedback")
