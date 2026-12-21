"""Copy previously published local annual tax PDFs to the configured cloud store."""

import argparse

import main  # Register the application's ORM models without starting the server.
from database import SessionLocal
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.tax import nc_annual_tax_computation
from models.user import nc_user
from services.payroll.audit import record_payroll_event
from services.payroll.storage import PROVIDER_LOCAL, configured_provider, get_payslip_document_store
from services.payroll.storage.coordination import protect_document_write
from services.payroll.tax_statement_pdf import (
    DRIVE_PREFIX, S3_PREFIX, delete_generated_tax_statement, local_tax_statement_path,
    store_tax_statement_pdf,
)
import security


def migrate(admin_email: str) -> int:
    provider = configured_provider()
    if provider == PROVIDER_LOCAL:
        raise ValueError("Configure S3 or Google Drive before migrating tax statements")
    store = get_payslip_document_store(provider=provider)
    with SessionLocal() as db:
        admin = db.query(nc_user).filter(
            nc_user.emailID == admin_email,
            nc_user.accessLevel == security.PAYROLL_ADMIN_ACCESS_LEVEL,
            nc_user.status == 1,
            nc_user.deleted.is_(False),
        ).first()
        if not admin:
            raise ValueError("An active Payroll Admin email is required")

        codes = [code for (code,) in db.query(nc_annual_tax_computation.tax_computation_code).filter(
            nc_annual_tax_computation.lifecycle_status == "published",
            nc_annual_tax_computation.statement_file_path.isnot(None),
            ~nc_annual_tax_computation.statement_file_path.startswith(S3_PREFIX),
            ~nc_annual_tax_computation.statement_file_path.startswith(DRIVE_PREFIX),
        ).all()]
        migrated = 0
        for code in codes:
            computation = db.query(nc_annual_tax_computation).filter_by(tax_computation_code=code).with_for_update().one()
            locator = computation.statement_file_path
            if not locator or locator.startswith((S3_PREFIX, DRIVE_PREFIX)):
                db.rollback()
                continue
            uploaded = None
            try:
                protect_document_write(db)
                employee = db.get(nc_EmployeeDetails, computation.employee_user_id)
                if not employee:
                    raise ValueError("Employee details are unavailable")
                uploaded = store_tax_statement_pdf(
                    computation=computation, employee_code=employee.employee_code,
                    local_path=local_tax_statement_path(locator), store=store,
                )
                computation.statement_file_path = uploaded
                record_payroll_event(db, actor_user_id=admin.user_id, action="annual_tax_storage_migrated",
                    employee_user_id=computation.employee_user_id, details={
                        "tax_computation_code": str(code), "tax_year": computation.tax_year,
                        "storage_provider": provider,
                    })
                db.commit()
                migrated += 1
            except Exception:
                db.rollback()
                delete_generated_tax_statement(uploaded)
                print(f"Migrated {migrated} statement(s) before migration stopped. Original local PDFs retained.")
                raise
        return migrated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-email", required=True, help="Registered Payroll Admin for the audit record")
    args = parser.parse_args()
    print(f"Migrated {migrate(args.admin_email)} annual tax statement(s). Original local PDFs retained.")
