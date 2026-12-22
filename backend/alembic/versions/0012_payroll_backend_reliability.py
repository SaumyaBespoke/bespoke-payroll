"""Persist employee sync results, delivery retry state, and staff token versions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012_payroll_backend_reliability"
down_revision = "0011_staff_password_login"


def upgrade():
    op.create_table(
        "payroll_employee_sync",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_successful_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_result", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_payroll_employee_sync_singleton"),
    )
    op.execute("INSERT INTO payroll_employee_sync (id) VALUES (1)")
    op.add_column("payroll_nucleus_sync", sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payroll_nucleus_sync", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payroll_nucleus_sync", sa.Column("delivery_generation", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("payroll_nucleus_sync", sa.Column("retry_requires_new_key", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE payroll_nucleus_sync SET retry_requires_new_key = true "
               "WHERE status = 'failed' AND last_error LIKE 'Nucleus rejected metadata (%'")
    op.add_column("nc_user", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("nc_user", "token_version")
    op.drop_column("payroll_nucleus_sync", "retry_requires_new_key")
    op.drop_column("payroll_nucleus_sync", "delivery_generation")
    op.drop_column("payroll_nucleus_sync", "sent_at")
    op.drop_column("payroll_nucleus_sync", "last_attempt_at")
    op.drop_table("payroll_employee_sync")
