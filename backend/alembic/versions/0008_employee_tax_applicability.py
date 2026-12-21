"""Support employee tax exemption for a financial year."""

from alembic import op
import sqlalchemy as sa

revision = "0008_employee_tax_applicability"
down_revision = "0007_private_identifiers"


def upgrade():
    op.add_column("nc_employee_tax_profile", sa.Column("tax_applicable", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("nc_employee_tax_profile", sa.Column("exemption_reason", sa.String(500), nullable=True))


def downgrade():
    op.drop_column("nc_employee_tax_profile", "exemption_reason")
    op.drop_column("nc_employee_tax_profile", "tax_applicable")
