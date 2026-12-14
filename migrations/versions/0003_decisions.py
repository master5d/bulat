"""users, api tokens, action stages, decisions and allocation runs

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _enum(cls_name, *values):
    return sa.Enum(*values, name=cls_name, native_enum=False, length=16)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("login", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("role", _enum("userrole", "owner", "staff", "master"), nullable=False),
        sa.Column("section_id", sa.UUID(), nullable=True),
        sa.Column("worker_id", sa.UUID(), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("login ~ '^[a-z0-9][a-z0-9._-]{1,63}$'", name=op.f("ck_users_login_format")),
        sa.CheckConstraint("(role = 'master') = (section_id IS NOT NULL)", name=op.f("ck_users_master_section")),
        sa.ForeignKeyConstraint(["section_id"], ["sections.id"], name=op.f("fk_users_section_id_sections")),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.id"], name=op.f("fk_users_worker_id_workers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("login", name=op.f("uq_users_login")),
        sa.UniqueConstraint("worker_id", name=op.f("uq_users_worker_id")),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("kind", _enum("tokenkind", "human", "agent"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("agent_name", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL)"
            " OR (kind = 'agent' AND user_id IS NULL AND agent_name IS NOT NULL)",
            name=op.f("ck_api_tokens_owner"),
        ),
        sa.CheckConstraint("agent_name IS NULL OR agent_name ~ '^[a-z][a-z0-9-]{1,31}$'", name=op.f("ck_api_tokens_agent_name_format")),
        sa.CheckConstraint("kind <> 'human' OR expires_at IS NOT NULL", name=op.f("ck_api_tokens_human_expires")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_api_tokens_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_api_tokens_token_hash")),
    )
    op.create_table(
        "action_stages",
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("stage", sa.SmallInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("stage BETWEEN 0 AND 2", name=op.f("ck_action_stages_stage_range")),
        sa.PrimaryKeyConstraint("action", name=op.f("pk_action_stages")),
    )
    op.create_table(
        "decisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", _enum("decisionstatus", "pending", "approved", "rejected", "expired", "failed"), nullable=False),
        sa.Column("proposed_by", sa.String(255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_doc", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.String(255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.String(64), nullable=True),
        sa.CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name=op.f("ck_decisions_decided")),
        sa.CheckConstraint("(status = 'failed') = (error IS NOT NULL)", name=op.f("ck_decisions_failed_error")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
    )
    op.create_index("ix_decisions_status_created_at", "decisions", ["status", "created_at"])
    op.create_table(
        "allocation_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("initiated_by", sa.String(255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_allocation_runs")),
    )
    op.add_column("shop_settings", sa.Column("decision_ttl_days", sa.Integer(), server_default="30", nullable=False))
    op.create_check_constraint(op.f("ck_shop_settings_decision_ttl_range"), "shop_settings", "decision_ttl_days BETWEEN 1 AND 365")
    op.create_index("uq_allocation_rules_active_position", "allocation_rules", ["position"], unique=True, postgresql_where=sa.text("active"))


def downgrade() -> None:
    op.drop_index("uq_allocation_rules_active_position", table_name="allocation_rules")
    op.drop_constraint(op.f("ck_shop_settings_decision_ttl_range"), "shop_settings", type_="check")
    op.drop_column("shop_settings", "decision_ttl_days")
    op.drop_table("allocation_runs")
    op.drop_index("ix_decisions_status_created_at", table_name="decisions")
    op.drop_table("decisions")
    op.drop_table("action_stages")
    op.drop_table("api_tokens")
    op.drop_table("users")
