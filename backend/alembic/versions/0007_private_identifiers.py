"""Store encrypted employee identifiers."""

from alembic import op
import sqlalchemy as sa

revision = "0007_private_identifiers"
down_revision = "0006_employee_designation_length"

FIELDS = ("account_number_encrypted", "pan_number_encrypted", "uan_number_encrypted")


def upgrade():
    for field in FIELDS:
        op.add_column("nc_employee_details", sa.Column(field, sa.Text(), nullable=True))


def downgrade():
    for field in reversed(FIELDS):
        op.drop_column("nc_employee_details", field)
