"""Add day tasks, blocking reasons and shift start.

Revision ID: 0025
Revises: 0024
"""
from uuid import UUID

import sqlalchemy as sa
from alembic import op


revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    reasons = op.create_table(
        "block_reasons",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("requires_note", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(reasons, [
        dict(id=UUID(int=position), code=code, name=name, position=position,
             active=True, requires_note=code == "other")
        for position, (code, name) in enumerate([
            ("no_parts", "Нет деталей или материала"),
            ("drawing_error", "Ошибка в чертеже"),
            ("wrong_task", "Неверное задание"),
            ("equipment_busy", "Занято оборудование"),
            ("other", "Другое"),
        ], start=1)
    ])
    op.create_table(
        "work_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("worker_id", sa.Uuid(), sa.ForeignKey("workers.id"), nullable=False),
        sa.Column("section_id", sa.Uuid(), sa.ForeignKey("sections.id"), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id")),
        sa.Column("task_date", sa.Date(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(1000), nullable=False),
        sa.Column("norm_hours", sa.Numeric(6, 2)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("issued_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("issued_at", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("blocked_reason_id", sa.Uuid(), sa.ForeignKey("block_reasons.id")),
        sa.Column("blocked_note", sa.String(1000)),
        sa.Column("blocked_at", sa.DateTime(timezone=True)),
        sa.Column("return_note", sa.String(1000)),
        sa.Column("carried_from", sa.Uuid(), sa.ForeignKey("work_tasks.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("char_length(text) >= 1", name="text_nonempty"),
        sa.CheckConstraint("norm_hours > 0", name="norm_hours_positive"),
        sa.CheckConstraint(
            "status IN ('draft', 'issued', 'started', 'submitted', 'accepted', 'blocked', 'returned', 'cancelled')",
            name="status_known",
        ),
    )
    op.add_column("time_entries", sa.Column("task_id", sa.Uuid(), sa.ForeignKey("work_tasks.id")))
    op.alter_column("time_entries", "order_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_time_entries_order_or_task"), "time_entries", "order_id IS NOT NULL OR task_id IS NOT NULL",
    )
    op.add_column("shop_settings", sa.Column("shift_start", sa.Time()))


def downgrade() -> None:
    op.drop_column("shop_settings", "shift_start")
    op.execute(sa.text("DELETE FROM time_entries WHERE order_id IS NULL"))
    op.alter_column("time_entries", "order_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_constraint(op.f("ck_time_entries_order_or_task"), "time_entries", type_="check")
    op.drop_column("time_entries", "task_id")
    op.drop_table("work_tasks")
    op.drop_table("block_reasons")
