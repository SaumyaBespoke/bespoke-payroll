"""Allow the full Nucleus job role title."""

from alembic import op
import sqlalchemy as sa

revision = "0006_employee_designation_length"
down_revision = "0005_employee_directory_email"


def upgrade():
    op.alter_column("nc_employee_details", "designation", existing_type=sa.String(100), type_=sa.String(255))


def downgrade():
    op.alter_column("nc_employee_details", "designation", existing_type=sa.String(255), type_=sa.String(100))
