"""Add S3 locators while preserving existing payslip providers."""

import sqlalchemy as sa
from alembic import op

revision = "0002_payslip_s3"
down_revision = "0001_payroll"

LEGACY_LOCATOR_CHECK = (
    '(payslip_storage_provider IS NULL AND (payslip_drive_file_id IS NULL OR '
    "payslip_drive_file_id = '') ) OR (payslip_storage_provider = 'local' AND payslip_file_path "
    "IS NOT NULL AND payslip_file_path <> '' AND payslip_file_path NOT LIKE 'gdrive:%' AND "
    "(payslip_drive_file_id IS NULL OR payslip_drive_file_id = '') ) OR (payslip_storage_provider "
    "= 'google_drive' AND payslip_drive_file_id IS NOT NULL AND payslip_drive_file_id <> '' AND "
    "(payslip_file_path IS NULL OR payslip_file_path = '') )"
)
S3_LOCATOR_CHECK = (
    "(payslip_storage_provider IS NOT DISTINCT FROM 's3' AND payslip_s3_object_key IS NOT NULL "
    "AND btrim(payslip_s3_object_key) <> '' AND payslip_file_path IS NULL AND "
    "payslip_drive_file_id IS NULL) OR (payslip_storage_provider IS DISTINCT FROM 's3' AND "
    'payslip_s3_object_key IS NULL AND ((payslip_storage_provider IS NULL AND '
    "(payslip_drive_file_id IS NULL OR payslip_drive_file_id = '') ) OR (payslip_storage_provider "
    "= 'local' AND payslip_file_path IS NOT NULL AND payslip_file_path <> '' AND "
    "payslip_file_path NOT LIKE 'gdrive:%' AND (payslip_drive_file_id IS NULL OR "
    "payslip_drive_file_id = '') ) OR (payslip_storage_provider = 'google_drive' AND "
    "payslip_drive_file_id IS NOT NULL AND payslip_drive_file_id <> '' AND (payslip_file_path IS "
    "NULL OR payslip_file_path = '') )))"
)


def _replace_checks(provider_check: str, locator_check: str) -> None:
    op.drop_constraint("ck_payslip_storage_locator", "nc_payslip", type_="check")
    op.drop_constraint("ck_payslip_storage_provider", "nc_payslip", type_="check")
    op.create_check_constraint("ck_payslip_storage_provider", "nc_payslip", provider_check)
    op.create_check_constraint("ck_payslip_storage_locator", "nc_payslip", locator_check)


def upgrade() -> None:
    op.add_column("nc_payslip", sa.Column("payslip_s3_object_key", sa.String(1024)))
    _replace_checks("payslip_storage_provider IN ('local', 'google_drive', 's3')", S3_LOCATOR_CHECK)


def downgrade() -> None:
    _replace_checks("payslip_storage_provider IN ('local', 'google_drive')", LEGACY_LOCATOR_CHECK)
    op.drop_column("nc_payslip", "payslip_s3_object_key")
