"""Add optional local staff passwords and shared login rate limits."""

from alembic import op
import sqlalchemy as sa

revision = "0011_staff_password_login"
down_revision = "0010_backfill_published_audit"


def upgrade():
    op.add_column("nc_user", sa.Column("password_hash", sa.String(255), nullable=True))
    op.create_table(
        "payroll_login_throttle",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_payroll_login_throttle_expires_at", "payroll_login_throttle", ["expires_at"])


def downgrade():
    op.drop_table("payroll_login_throttle")
    op.drop_column("nc_user", "password_hash")
