"""create standalone payroll schema

Revision ID: 0001_payroll
Create Date: 2026-12-15 16:29:12.887287

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001_payroll'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute('CREATE SEQUENCE compensation_code_seq')
    op.create_table('nc_user',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('emailID', sa.String(length=254), nullable=False),
    sa.Column('firstName', sa.String(length=100), nullable=False),
    sa.Column('lastName', sa.String(length=100), nullable=False),
    sa.Column('accessLevel', sa.Integer(), nullable=False),
    sa.Column('status', sa.Integer(), server_default='1', nullable=False),
    sa.Column('deleted', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.CheckConstraint('"accessLevel" IN (3, 4)', name='ck_payroll_finance_role'),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_index(
        "uq_payroll_staff_email", "nc_user", [sa.text('lower("emailID")')],
        unique=True, postgresql_where=sa.text('"accessLevel" IN (3, 4)'),
    )
    op.create_table('nc_employee_details',
    sa.Column('job_code', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('employee_code', sa.String(length=50), nullable=False),
    sa.Column('first_name', sa.String(length=100), nullable=False),
    sa.Column('middle_name', sa.String(length=100), nullable=True),
    sa.Column('last_name', sa.String(length=100), nullable=False),
    sa.Column('designation', sa.String(length=100), nullable=True),
    sa.Column('department', sa.String(length=100), nullable=True),
    sa.Column('bank_name', sa.String(length=100), nullable=True),
    sa.Column('account_last_four', sa.String(length=4), nullable=True),
    sa.Column('deleted', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.CheckConstraint('job_code = user_id', name='ck_employee_job_matches_profile_id'),
    sa.PrimaryKeyConstraint('job_code'),
    sa.UniqueConstraint('employee_code', name='uq_employee_code'),
    sa.UniqueConstraint('user_id')
    )
    op.create_table('nc_employee_tax_profile',
    sa.Column('tax_profile_code', sa.UUID(), nullable=False),
    sa.Column('employee_user_id', sa.UUID(), nullable=False),
    sa.Column('tax_year', sa.String(length=7), nullable=False),
    sa.Column('tax_regime', sa.String(length=10), nullable=False),
    sa.Column('residency_status', sa.String(length=30), nullable=False),
    sa.Column('employment_start_date', sa.Date(), nullable=True),
    sa.Column('employment_end_date', sa.Date(), nullable=True),
    sa.Column('other_income', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('previous_employer_taxable_income', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('previous_employer_tds', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('declarations', sa.JSON(), nullable=False),
    sa.Column('approved_declarations', sa.JSON(), nullable=False),
    sa.Column('lifecycle_status', sa.String(length=20), nullable=False),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_by', sa.UUID(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("lifecycle_status IN ('draft', 'approved')", name='ck_employee_tax_profile_status'),
    sa.CheckConstraint("tax_regime IN ('new', 'old')", name='ck_employee_tax_profile_regime'),
    sa.ForeignKeyConstraint(['approved_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['employee_user_id'], ['nc_employee_details.user_id'], ),
    sa.ForeignKeyConstraint(['updated_by'], ['nc_user.user_id'], ),
    sa.PrimaryKeyConstraint('tax_profile_code'),
    sa.UniqueConstraint('employee_user_id', 'tax_year', name='uq_employee_tax_profile_year')
    )
    op.create_index(op.f('ix_nc_employee_tax_profile_employee_user_id'), 'nc_employee_tax_profile', ['employee_user_id'], unique=False)
    op.create_index(op.f('ix_nc_employee_tax_profile_tax_year'), 'nc_employee_tax_profile', ['tax_year'], unique=False)
    op.create_table('nc_payroll_run',
    sa.Column('payroll_run_code', sa.UUID(), nullable=False),
    sa.Column('pay_period', sa.String(length=7), nullable=False),
    sa.Column('lifecycle_status', sa.String(length=20), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_by', sa.UUID(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('published_by', sa.UUID(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("left(pay_period, 4) <> '0000'", name='ck_payroll_run_pay_period_nonzero_year'),
    sa.CheckConstraint("lifecycle_status IN ('preparing', 'partially_published', 'published')", name='ck_payroll_run_lifecycle_status'),
    sa.CheckConstraint("pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name='ck_payroll_run_pay_period_format'),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['published_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['updated_by'], ['nc_user.user_id'], ),
    sa.PrimaryKeyConstraint('payroll_run_code'),
    sa.UniqueConstraint('pay_period', name='uq_payroll_run_pay_period')
    )
    op.create_index(op.f('ix_nc_payroll_run_pay_period'), 'nc_payroll_run', ['pay_period'], unique=False)
    op.create_table('nc_tax_policy_version',
    sa.Column('tax_policy_code', sa.UUID(), nullable=False),
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('jurisdiction_code', sa.String(length=50), nullable=False),
    sa.Column('tax_year', sa.String(length=7), nullable=False),
    sa.Column('tax_regime', sa.String(length=10), nullable=False),
    sa.Column('version', sa.String(length=30), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('rules', sa.JSON(), nullable=False),
    sa.Column('lifecycle_status', sa.String(length=20), nullable=False),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("lifecycle_status IN ('draft', 'active', 'retired')", name='ck_tax_policy_status'),
    sa.CheckConstraint("tax_regime IN ('new', 'old')", name='ck_tax_policy_regime'),
    sa.ForeignKeyConstraint(['approved_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.PrimaryKeyConstraint('tax_policy_code'),
    sa.UniqueConstraint('country_code', 'jurisdiction_code', 'tax_year', 'tax_regime', 'version', name='uq_tax_policy_scope_version')
    )
    op.create_index(op.f('ix_nc_tax_policy_version_tax_year'), 'nc_tax_policy_version', ['tax_year'], unique=False)
    op.create_index('uq_active_tax_policy_scope', 'nc_tax_policy_version', ['country_code', 'jurisdiction_code', 'tax_year', 'tax_regime'], unique=True, postgresql_where=sa.text("lifecycle_status = 'active'"))
    op.create_table('nc_annual_tax_computation',
    sa.Column('tax_computation_code', sa.UUID(), nullable=False),
    sa.Column('employee_user_id', sa.UUID(), nullable=False),
    sa.Column('tax_profile_code', sa.UUID(), nullable=False),
    sa.Column('tax_policy_code', sa.UUID(), nullable=False),
    sa.Column('tax_year', sa.String(length=7), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('projected_annual_income', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('taxable_income', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('projected_annual_tax', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tds_deducted_ytd', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('remaining_tds', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('recommended_monthly_tds', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('calculation_snapshot', sa.JSON(), nullable=False),
    sa.Column('statement_file_path', sa.String(length=255), nullable=True),
    sa.Column('lifecycle_status', sa.String(length=20), nullable=False),
    sa.Column('published_by', sa.UUID(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("lifecycle_status IN ('draft', 'reviewed', 'published')", name='ck_annual_tax_computation_status'),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['employee_user_id'], ['nc_employee_details.user_id'], ),
    sa.ForeignKeyConstraint(['published_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['tax_policy_code'], ['nc_tax_policy_version.tax_policy_code'], ),
    sa.ForeignKeyConstraint(['tax_profile_code'], ['nc_employee_tax_profile.tax_profile_code'], ),
    sa.PrimaryKeyConstraint('tax_computation_code'),
    sa.UniqueConstraint('employee_user_id', 'tax_year', 'version', name='uq_annual_tax_computation_version')
    )
    op.create_index(op.f('ix_nc_annual_tax_computation_employee_user_id'), 'nc_annual_tax_computation', ['employee_user_id'], unique=False)
    op.create_index(op.f('ix_nc_annual_tax_computation_tax_year'), 'nc_annual_tax_computation', ['tax_year'], unique=False)
    op.create_table('nc_compensation_details',
    sa.Column('tid', sa.UUID(), nullable=False),
    sa.Column('tcode', sa.Integer(), server_default=sa.text("nextval('compensation_code_seq')"), nullable=False),
    sa.Column('job_code', sa.UUID(), nullable=False),
    sa.Column('status', sa.Integer(), nullable=True),
    sa.Column('basic_salary', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('hra', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('special_allowance', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('bonus', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('pf', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('employer_pf', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('professional_tax', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('tds', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('net_pay', sa.Integer(), nullable=True),
    sa.Column('effective_from', sa.Date(), nullable=True),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('annual_ctc', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('currency_code', sa.String(length=3), server_default=sa.text("'INR'"), nullable=False),
    sa.Column('pf_applicable', sa.Boolean(), nullable=True),
    sa.Column('professional_tax_state', sa.String(length=50), nullable=True),
    sa.Column('salary_revision_reason', sa.String(length=500), nullable=True),
    sa.Column('deleted', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('updated_by', sa.UUID(), nullable=True),
    sa.Column('crdate_time', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('update_time', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from', name='ck_compensation_effective_dates'),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['job_code'], ['nc_employee_details.job_code'], ),
    sa.ForeignKeyConstraint(['updated_by'], ['nc_user.user_id'], ),
    sa.PrimaryKeyConstraint('tid'),
    sa.UniqueConstraint('job_code', 'effective_from', name='uq_compensation_job_effective_from')
    )
    op.create_index(op.f('ix_nc_compensation_details_crdate_time'), 'nc_compensation_details', ['crdate_time'], unique=False)
    op.create_index(op.f('ix_nc_compensation_details_effective_from'), 'nc_compensation_details', ['effective_from'], unique=False)
    op.create_index(op.f('ix_nc_compensation_details_tcode'), 'nc_compensation_details', ['tcode'], unique=True)
    op.create_table('nc_payslip',
    sa.Column('job_code', sa.UUID(), nullable=True),
    sa.Column('payslip_code', sa.UUID(), nullable=False),
    sa.Column('payslip_name', sa.String(length=100), nullable=True),
    sa.Column('payslip_file_path', sa.String(length=255), nullable=True),
    sa.Column('payslip_storage_provider', sa.String(length=20), nullable=True),
    sa.Column('payslip_drive_file_id', sa.String(length=128), nullable=True),
    sa.Column('payroll_run_code', sa.UUID(), nullable=True),
    sa.Column('pay_period', sa.String(length=7), nullable=True),
    sa.Column('compensation_code', sa.UUID(), nullable=True),
    sa.Column('period_start', sa.Date(), nullable=True),
    sa.Column('period_end', sa.Date(), nullable=True),
    sa.Column('payment_date', sa.Date(), nullable=True),
    sa.Column('paid_days', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('lop_days', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('gross_earnings', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('total_deductions', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('net_pay', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('employee_snapshot', sa.JSON(), nullable=True),
    sa.Column('calculation_snapshot', sa.JSON(), nullable=True),
    sa.Column('lifecycle_status', sa.String(length=20), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('correction_reason', sa.String(length=500), nullable=True),
    sa.Column('supersedes_payslip_code', sa.UUID(), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_by', sa.UUID(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reviewed_by', sa.UUID(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('rejection_reason', sa.String(length=500), nullable=True),
    sa.Column('rejected_by', sa.UUID(), nullable=True),
    sa.Column('rejected_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('published_by', sa.UUID(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("(payslip_storage_provider IS NULL AND (payslip_drive_file_id IS NULL OR payslip_drive_file_id = '') ) OR (payslip_storage_provider = 'local' AND payslip_file_path IS NOT NULL AND payslip_file_path <> '' AND payslip_file_path NOT LIKE 'gdrive:%%' AND (payslip_drive_file_id IS NULL OR payslip_drive_file_id = '') ) OR (payslip_storage_provider = 'google_drive' AND payslip_drive_file_id IS NOT NULL AND payslip_drive_file_id <> '' AND (payslip_file_path IS NULL OR payslip_file_path = '') )", name='ck_payslip_storage_locator'),
    sa.CheckConstraint("lifecycle_status IN ('draft', 'reviewed', 'rejected', 'published')", name='ck_payslip_lifecycle_status'),
    sa.CheckConstraint("payslip_storage_provider IS NULL OR payslip_storage_provider IN ('local', 'google_drive')", name='ck_payslip_storage_provider'),
    sa.ForeignKeyConstraint(['compensation_code'], ['nc_compensation_details.tid'], ),
    sa.ForeignKeyConstraint(['created_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['job_code'], ['nc_employee_details.user_id'], ),
    sa.ForeignKeyConstraint(['payroll_run_code'], ['nc_payroll_run.payroll_run_code'], ),
    sa.ForeignKeyConstraint(['published_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['rejected_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['reviewed_by'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['supersedes_payslip_code'], ['nc_payslip.payslip_code'], ),
    sa.ForeignKeyConstraint(['updated_by'], ['nc_user.user_id'], ),
    sa.PrimaryKeyConstraint('payslip_code'),
    sa.UniqueConstraint('job_code', 'pay_period', 'version', name='uq_payslip_employee_period_version')
    )
    op.create_index(op.f('ix_nc_payslip_created_at'), 'nc_payslip', ['created_at'], unique=False)
    op.create_index(op.f('ix_nc_payslip_payroll_run_code'), 'nc_payslip', ['payroll_run_code'], unique=False)
    op.create_table('nc_payroll_audit_event',
    sa.Column('audit_event_code', sa.UUID(), nullable=False),
    sa.Column('actor_user_id', sa.UUID(), nullable=False),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('payroll_run_code', sa.UUID(), nullable=True),
    sa.Column('payslip_code', sa.UUID(), nullable=True),
    sa.Column('employee_user_id', sa.UUID(), nullable=True),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_user_id'], ['nc_user.user_id'], ),
    sa.ForeignKeyConstraint(['employee_user_id'], ['nc_employee_details.user_id'], ),
    sa.ForeignKeyConstraint(['payroll_run_code'], ['nc_payroll_run.payroll_run_code'], ),
    sa.ForeignKeyConstraint(['payslip_code'], ['nc_payslip.payslip_code'], ),
    sa.PrimaryKeyConstraint('audit_event_code')
    )
    op.create_index(op.f('ix_nc_payroll_audit_event_action'), 'nc_payroll_audit_event', ['action'], unique=False)
    op.create_index(op.f('ix_nc_payroll_audit_event_actor_user_id'), 'nc_payroll_audit_event', ['actor_user_id'], unique=False)
    op.create_index(op.f('ix_nc_payroll_audit_event_created_at'), 'nc_payroll_audit_event', ['created_at'], unique=False)
    op.create_index(op.f('ix_nc_payroll_audit_event_employee_user_id'), 'nc_payroll_audit_event', ['employee_user_id'], unique=False)
    op.create_index(op.f('ix_nc_payroll_audit_event_payroll_run_code'), 'nc_payroll_audit_event', ['payroll_run_code'], unique=False)
    op.create_index(op.f('ix_nc_payroll_audit_event_payslip_code'), 'nc_payroll_audit_event', ['payslip_code'], unique=False)
    op.create_table('nc_payslip_line',
    sa.Column('payslip_line_code', sa.UUID(), nullable=False),
    sa.Column('payslip_code', sa.UUID(), nullable=False),
    sa.Column('line_type', sa.String(length=20), nullable=False),
    sa.Column('line_key', sa.String(length=50), nullable=False),
    sa.Column('display_label', sa.String(length=100), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('display_order', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=30), nullable=False),
    sa.CheckConstraint("line_type IN ('earning', 'deduction')", name='ck_payslip_line_type'),
    sa.CheckConstraint('amount >= 0', name='ck_payslip_line_amount_nonnegative'),
    sa.ForeignKeyConstraint(['payslip_code'], ['nc_payslip.payslip_code'], ),
    sa.PrimaryKeyConstraint('payslip_line_code'),
    sa.UniqueConstraint('payslip_code', 'line_key', name='uq_payslip_line_key')
    )
    op.create_index(op.f('ix_nc_payslip_line_payslip_code'), 'nc_payslip_line', ['payslip_code'], unique=False)


    op.create_table(
        "payroll_nucleus_sync",
        sa.Column("payslip_code", sa.UUID(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("nucleus_payslip_code", sa.UUID()),
        sa.Column("last_error", sa.Text()),
        sa.CheckConstraint("status IN ('pending', 'sent', 'failed')", name="ck_payroll_nucleus_sync_status"),
        sa.ForeignKeyConstraint(["payslip_code"], ["nc_payslip.payslip_code"]),
        sa.PrimaryKeyConstraint("payslip_code"),
    )
    op.create_index("ix_payroll_nucleus_sync_next_attempt_at", "payroll_nucleus_sync", ["next_attempt_at"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("payroll_nucleus_sync")
    op.drop_index(op.f('ix_nc_payslip_line_payslip_code'), table_name='nc_payslip_line')
    op.drop_table('nc_payslip_line')
    op.drop_index(op.f('ix_nc_payroll_audit_event_payslip_code'), table_name='nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payroll_audit_event_payroll_run_code'), table_name='nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payroll_audit_event_employee_user_id'), table_name='nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payroll_audit_event_created_at'), table_name='nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payroll_audit_event_actor_user_id'), table_name='nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payroll_audit_event_action'), table_name='nc_payroll_audit_event')
    op.drop_table('nc_payroll_audit_event')
    op.drop_index(op.f('ix_nc_payslip_payroll_run_code'), table_name='nc_payslip')
    op.drop_index(op.f('ix_nc_payslip_created_at'), table_name='nc_payslip')
    op.drop_table('nc_payslip')
    op.drop_index(op.f('ix_nc_compensation_details_tcode'), table_name='nc_compensation_details')
    op.drop_index(op.f('ix_nc_compensation_details_effective_from'), table_name='nc_compensation_details')
    op.drop_index(op.f('ix_nc_compensation_details_crdate_time'), table_name='nc_compensation_details')
    op.drop_table('nc_compensation_details')
    op.drop_index(op.f('ix_nc_annual_tax_computation_tax_year'), table_name='nc_annual_tax_computation')
    op.drop_index(op.f('ix_nc_annual_tax_computation_employee_user_id'), table_name='nc_annual_tax_computation')
    op.drop_table('nc_annual_tax_computation')
    op.drop_index('uq_active_tax_policy_scope', table_name='nc_tax_policy_version', postgresql_where=sa.text("lifecycle_status = 'active'"))
    op.drop_index(op.f('ix_nc_tax_policy_version_tax_year'), table_name='nc_tax_policy_version')
    op.drop_table('nc_tax_policy_version')
    op.drop_index(op.f('ix_nc_payroll_run_pay_period'), table_name='nc_payroll_run')
    op.drop_table('nc_payroll_run')
    op.drop_index(op.f('ix_nc_employee_tax_profile_tax_year'), table_name='nc_employee_tax_profile')
    op.drop_index(op.f('ix_nc_employee_tax_profile_employee_user_id'), table_name='nc_employee_tax_profile')
    op.drop_table('nc_employee_tax_profile')
    op.drop_table('nc_employee_details')
    op.drop_index('uq_payroll_staff_email', table_name='nc_user')
    op.drop_table('nc_user')
    op.execute('DROP SEQUENCE compensation_code_seq')
