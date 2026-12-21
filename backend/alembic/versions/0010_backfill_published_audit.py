"""Record missing employee-specific events for previously published payslips."""

from alembic import op

revision = "0010_backfill_published_audit"
down_revision = "0009_tax_applicability_revision"


def upgrade():
    op.execute("""
        INSERT INTO nc_payroll_audit_event (
            audit_event_code, actor_user_id, action, payroll_run_code,
            payslip_code, employee_user_id, details, created_at
        )
        SELECT gen_random_uuid(), p.published_by, 'payslip_published',
            p.payroll_run_code, p.payslip_code, p.job_code,
            json_build_object(
                'pay_period', p.pay_period,
                'version', p.version,
                'reconstructed_from_publication', true
            ),
            p.published_at
        FROM nc_payslip p
        WHERE p.lifecycle_status = 'published'
          AND p.published_by IS NOT NULL
          AND p.published_at IS NOT NULL
          AND p.job_code IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM nc_payroll_audit_event e
              WHERE e.payslip_code = p.payslip_code AND e.action = 'payslip_published'
          )
    """)


def downgrade():
    # These are historical publication records; retain them on downgrade.
    pass
