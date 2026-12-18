"""Add work location and masked statutory fields to Payroll profiles."""

import sqlalchemy as sa
from alembic import op

revision = "0003_employee_payslip_fields"
down_revision = "0002_payslip_s3"


def upgrade() -> None:
    op.add_column("nc_employee_details", sa.Column("work_location", sa.String(100)))
    op.add_column("nc_employee_details", sa.Column("pan_last_four", sa.String(4)))
    op.add_column("nc_employee_details", sa.Column("uan_last_four", sa.String(4)))
    op.add_column("nc_employee_details", sa.Column("is_demo", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    for column in ("is_demo", "uan_last_four", "pan_last_four", "work_location"):
        op.drop_column("nc_employee_details", column)
