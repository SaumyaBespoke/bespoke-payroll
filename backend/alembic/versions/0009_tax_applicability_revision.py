"""Version changes to employee tax applicability."""

from alembic import op
import sqlalchemy as sa

revision = "0009_tax_applicability_revision"
down_revision = "0008_employee_tax_applicability"


def upgrade():
    op.add_column("nc_employee_tax_profile", sa.Column("tax_applicability_revision", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("nc_employee_tax_profile", "tax_applicability_revision")
