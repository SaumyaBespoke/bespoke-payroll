"""Payroll run completeness, review, and publication workflow."""

from datetime import datetime, timezone
from time import perf_counter

from fastapi import HTTPException
from sqlalchemy import exists
from sqlalchemy.exc import SQLAlchemyError

from models.payroll.payslips import nc_payslip
from models.employeeDetails import nc_EmployeeDetails
from services.payroll.audit import record_payroll_event
from services.payroll.calculation import eligible_payroll_employee_query
from services.payroll.nucleus_sync import queue_publication
from services.payroll.payslip_documents import verify_payslip_documents_available
from services.payroll.payslip_versions import current_run_payslips_query
from services.payroll.timing import log_timing, timed_operation


def _eligible_employee_users(db):
    return eligible_payroll_employee_query(db)


def _linked_payslip_exists(payroll_run_code):
    return exists().where(
        nc_payslip.payroll_run_code == payroll_run_code,
        nc_payslip.job_code == nc_EmployeeDetails.user_id,
    )


def payroll_run_completeness(db, *, payroll_run, missing_basis: str, offset: int, limit: int) -> dict:
    """Return counts and page of eligible employees missing a payslip."""
    eligible_employees = _eligible_employee_users(db)
    expected_employee_count = eligible_employees.count()
    linked_payslip_exists = _linked_payslip_exists(payroll_run.payroll_run_code)
    published_payslip_exists = exists().where(
        nc_payslip.payroll_run_code == payroll_run.payroll_run_code,
        nc_payslip.job_code == nc_EmployeeDetails.user_id,
        nc_payslip.lifecycle_status == "published",
    )
    linked_payslip_count = expected_employee_count - eligible_employees.filter(~linked_payslip_exists).count()
    published_payslip_count = expected_employee_count - eligible_employees.filter(~published_payslip_exists).count()
    matching_payslip_exists = linked_payslip_exists if missing_basis == "linked" else published_payslip_exists
    missing_query = eligible_employees.filter(~matching_payslip_exists)
    missing_employees = (
        missing_query.order_by(nc_EmployeeDetails.first_name.asc(), nc_EmployeeDetails.last_name.asc(), nc_EmployeeDetails.user_id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "expected_employee_count": expected_employee_count,
        "linked_payslip_count": linked_payslip_count,
        "published_payslip_count": published_payslip_count,
        "missing_employee_count": missing_query.count(),
        "missing_employees": missing_employees,
    }


def apply_payroll_run_publication(db, *, payroll_run, payroll_admin, payslip_codes=None) -> tuple[list, datetime]:
    """Publish reviewed payslips inside the caller's transaction.

    This reads each stored PDF to keep the existing availability rule. It does
    not create, replace, or delete a file, and it does not commit.
    """
    was_published = payroll_run.lifecycle_status == "published"
    payslips = current_run_payslips_query(db, payroll_run.payroll_run_code, lock=True).all()
    if not payslips:
        raise HTTPException(status_code=409, detail="No payslips are available for publication")
    payslips_to_publish = [payslip for payslip in payslips if payslip.lifecycle_status == "reviewed"
                           and (payslip_codes is None or payslip.payslip_code in payslip_codes)]
    if payslip_codes is not None and {payslip.payslip_code for payslip in payslips_to_publish} != set(payslip_codes):
        raise HTTPException(status_code=409, detail="Select only approved current payslips from this payroll run")
    if not payslips_to_publish:
        raise HTTPException(status_code=409, detail="No reviewed payslips are available for publication")
    with timed_operation("monthly_publication_verify_pdfs", count=len(payslips_to_publish)):
        verify_payslip_documents_available(
            payslips_to_publish,
            unavailable_detail="A payslip PDF is unavailable for batch publication",
        )
    employee_ids = {payslip.job_code for payslip in payslips_to_publish}
    employees = {employee.user_id: employee for employee in db.query(nc_EmployeeDetails).filter(
        nc_EmployeeDetails.user_id.in_(employee_ids)).all()}
    if set(employees) != employee_ids:
        raise HTTPException(409, "A payslip is missing its payroll employee profile")
    published_at = datetime.now(timezone.utc)
    for payslip in payslips_to_publish:
        queue_publication(db, payslip, employee=employees[payslip.job_code])
        payslip.lifecycle_status = "published"
        payslip.published_by = payroll_admin.user_id
        payslip.published_at = published_at
        payslip.updated_by = payroll_admin.user_id
        payslip.updated_at = published_at
        record_payroll_event(
            db, actor_user_id=payroll_admin.user_id, action="payslip_published",
            payroll_run_code=payroll_run.payroll_run_code, payslip_code=payslip.payslip_code,
            employee_user_id=payslip.job_code, details={
                "pay_period": payslip.pay_period, "version": payslip.version,
            },
        )
    if not was_published:
        has_unresolved_payslip = any(payslip.lifecycle_status != "published" for payslip in payslips)
        payroll_run.lifecycle_status = "partially_published" if has_unresolved_payslip else "published"
    if payroll_run.lifecycle_status == "published" and not payroll_run.published_at:
        payroll_run.published_by = payroll_admin.user_id
        payroll_run.published_at = published_at
    payroll_run.updated_by = payroll_admin.user_id
    payroll_run.updated_at = published_at
    record_payroll_event(
        db,
        actor_user_id=payroll_admin.user_id,
        action=(
            "published_payslips_added_to_closed_payroll"
            if was_published
            else ("payroll_run_published" if payroll_run.lifecycle_status == "published" else "payroll_run_partially_published")
        ),
        payroll_run_code=payroll_run.payroll_run_code,
        details={
            "published_payslip_count": len(payslips_to_publish),
            "lifecycle_status": payroll_run.lifecycle_status,
        },
    )
    return payslips_to_publish, published_at


def publish_payroll_run(db, *, payroll_run, payroll_admin, payslip_codes=None) -> tuple[list, datetime]:
    """Publish reviewed payslips and commit for the existing payroll route."""
    started = perf_counter()
    published_count = 0
    status = "failed"
    try:
        published = apply_payroll_run_publication(db, payroll_run=payroll_run, payroll_admin=payroll_admin, payslip_codes=payslip_codes)
        db.commit()
        db.refresh(payroll_run)
        published_count = len(published[0])
        status = "success"
    except (HTTPException, SQLAlchemyError):
        db.rollback()
        raise
    finally:
        log_timing("monthly_publication_batch", started, published=published_count, status=status)
    return published
