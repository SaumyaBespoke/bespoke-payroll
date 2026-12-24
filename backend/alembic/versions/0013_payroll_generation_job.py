"""Persist queued payroll generation requests and their results."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013_payroll_generation_job"
down_revision = "0012_payroll_backend_reliability"


def upgrade():
    op.create_table(
        "payroll_generation_job",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("pay_period", sa.String(7), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("employee_user_ids", postgresql.JSONB(), nullable=False),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("nc_user.user_id"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("result", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('queued', 'completed', 'failed')", name="ck_payroll_generation_job_status"),
    )
    op.create_index("ix_payroll_generation_job_pay_period", "payroll_generation_job", ["pay_period"])
    op.create_index("uq_payroll_generation_job_active_period", "payroll_generation_job", ["pay_period"],
                    unique=True, postgresql_where=sa.text("status = 'queued'"))


def downgrade():
    op.drop_table("payroll_generation_job")
