"""Preserve work email from the employee directory."""

import sqlalchemy as sa
from alembic import op

revision = "0005_employee_directory_email"
down_revision = "0004_payroll_schedule_inputs"


def upgrade():
    op.add_column("nc_employee_details", sa.Column("work_email", sa.String(254)))


def downgrade():
    op.drop_column("nc_employee_details", "work_email")
