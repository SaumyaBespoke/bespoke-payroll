"""Add configurable monthly scheduling and per-employee inputs."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0004_payroll_schedule_inputs"
down_revision = "0003_employee_payslip_fields"


def upgrade():
    op.create_table(
        "payroll_schedule",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("day_of_month", sa.Integer(), nullable=False),
        sa.Column("next_date", sa.Date()),
        sa.Column("updated_by", postgresql.UUID(), sa.ForeignKey("nc_user.user_id")),
        sa.Column("last_period", sa.String(7)),
        sa.Column("last_result", postgresql.JSONB()),
        sa.CheckConstraint("id = 1", name="ck_payroll_schedule_singleton"),
        sa.CheckConstraint("day_of_month BETWEEN 1 AND 31", name="ck_payroll_schedule_day"),
    )
    op.execute("INSERT INTO payroll_schedule (id, enabled, day_of_month) VALUES (1, false, 28)")
    op.execute("""
        UPDATE payroll_nucleus_sync AS sync
        SET payload = ((sync.payload::jsonb - 'payslip_code') ||
            jsonb_build_object('storage_provider', slip.payslip_storage_provider,
            'drive_file_id', slip.payslip_drive_file_id, 's3_object_key', slip.payslip_s3_object_key))::json,
            status = 'pending', next_attempt_at = now(), last_error = NULL
        FROM nc_payslip AS slip
        WHERE sync.payslip_code = slip.payslip_code
            AND sync.status IN ('pending', 'failed')
            AND sync.nucleus_payslip_code IS NULL
            AND sync.payload::jsonb ? 'payslip_code'
            AND slip.payslip_storage_provider IN ('s3', 'google_drive')
    """)
    op.create_table(
        "payroll_monthly_input",
        sa.Column("employee_id", postgresql.UUID(), sa.ForeignKey("nc_employee_details.user_id"), primary_key=True),
        sa.Column("pay_period", sa.String(7), primary_key=True),
        sa.Column("items", postgresql.JSONB(), nullable=False),
        sa.Column("updated_by", postgresql.UUID(), sa.ForeignKey("nc_user.user_id"), nullable=False),
    )


def downgrade():
    op.drop_table("payroll_monthly_input")
    op.drop_table("payroll_schedule")
