"""Employment Payslips orchestration (Super Admin and Payroll Admin).

GET  /orchestration/payroll                 live snapshot of one run
POST /orchestration/payroll/generate        create the month's run + generate PDFs
POST /orchestration/payroll/approve-and-publish approve and publish drafts
"""

from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

import security
from database import get_db
from services.payroll.access import require_payslip_workflow_operator, require_active_payroll_admin
from services.payroll.generation_jobs import enqueue_generation, latest_generation_job
from services.payroll.document_recovery import recover_published_payslip
from models.payroll.runs import nc_payroll_run
from models.payroll.payslips import nc_payslip
from schemas.payroll.runs import CalculatePayrollRunRequest
from services.payroll.calculation import calculate_payroll_run, eligible_payroll_employee_query, resolve_payroll_readiness
from models.employeeDetails import nc_EmployeeDetails
from services.payroll.storage.coordination import generation_in_progress
from services.payroll.payslip_versions import has_newer_payslip_version
from services.payroll.orchestration_view import OPEN_RUN_STATES, approve_and_publish, generate_for_period, orchestration_snapshot

router = APIRouter()


class GenerateRequest(BaseModel):
    pay_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    payment_date: Optional[date] = None
    background: bool = False
    employee_user_ids: Optional[list[UUID]] = Field(default=None, min_length=1, max_length=1000)

    @field_validator("pay_period")
    @classmethod
    def valid_year(cls, value):
        if value.startswith("0000"):
            raise ValueError("Invalid payroll year")
        return value


class ApproveAndPublishRequest(BaseModel):
    payroll_run_code: UUID
    payslip_codes: Optional[list[UUID]] = Field(default=None, min_length=1, max_length=1000)


@router.get("/orchestration/payroll")
def payroll_orchestration(
    payroll_run_code: UUID | None = Query(default=None),
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Stages, payslip sheet, recipients and activity for one payroll run."""
    require_payslip_workflow_operator(current_user, db)
    return orchestration_snapshot(db, payroll_run_code=payroll_run_code)


@router.get("/orchestration/payroll/readiness")
def payroll_readiness(
    pay_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """List the active employees and their draft-generation readiness for a month."""
    require_payslip_workflow_operator(current_user, db)
    if pay_period.startswith("0000"):
        raise HTTPException(422, "Invalid payroll year")
    employees = eligible_payroll_employee_query(db).order_by(nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name).all()
    ready, skipped, _, _ = resolve_payroll_readiness(db, employees=employees, pay_period=pay_period)
    ready_ids = {employee.user_id for employee, _, _ in ready}
    skipped_by_id = {item["employee_user_id"]: item for item in skipped}
    run = db.query(nc_payroll_run).filter_by(pay_period=pay_period).first()
    rows = []
    for employee in employees:
        issue = skipped_by_id.get(str(employee.user_id))
        if employee.user_id in ready_ids:
            readiness, reason = "ready", None
        else:
            readiness, reason = issue["status"], issue["reason"]
        rows.append({"employee_id": str(employee.user_id), "employee_code": employee.employee_code, "full_name": employee.full_name, "status": readiness, "reason": reason})
    return {"pay_period": pay_period, "employees": rows, "ready_count": len(ready_ids), "can_generate": run is None or run.lifecycle_status in OPEN_RUN_STATES}


@router.get("/orchestration/payroll/generation")
def payroll_generation_progress(
    pay_period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    require_payslip_workflow_operator(current_user, db)
    run = db.query(nc_payroll_run).filter_by(pay_period=pay_period).first()
    return {"payroll_run_code": str(run.payroll_run_code) if run else None,
            "generation_in_progress": bool(run and generation_in_progress(db, run.payroll_run_code)),
            "generation_job": latest_generation_job(db, pay_period)}


@router.post("/orchestration/payroll/generate")
def payroll_orchestration_generate(
    body: GenerateRequest,
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Step 1: create the month's run if needed and generate draft payslip PDFs."""
    actor = require_payslip_workflow_operator(current_user, db)
    if body.background:
        return enqueue_generation(db, actor=actor, pay_period=body.pay_period, payment_date=body.payment_date,
                                  employee_user_ids=body.employee_user_ids)
    return generate_for_period(db, actor=actor, pay_period=body.pay_period, payment_date=body.payment_date,
                               employee_user_ids=body.employee_user_ids)


@router.post("/orchestration/payroll/approve-and-publish")
def payroll_orchestration_approve_and_publish(
    body: ApproveAndPublishRequest,
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Steps 2-3: approve and publish all drafts or the selected drafts."""
    actor = require_payslip_workflow_operator(current_user, db)
    return approve_and_publish(
        db, actor=actor, payroll_run_code=body.payroll_run_code,
        payslip_codes=body.payslip_codes,
    )


class RegenerateRequest(BaseModel):
    payment_date: date | None = None
    correction_reason: str | None = Field(default=None, max_length=500)


@router.post("/payslips/{payslip_code}/regenerate")
def regenerate_draft(payslip_code: UUID, body: RegenerateRequest | None = None, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    source = db.get(nc_payslip, payslip_code)
    if not source or not source.payroll_run_code:
        raise HTTPException(404, "Monthly payslip not found")
    run = db.query(nc_payroll_run).filter_by(payroll_run_code=source.payroll_run_code).with_for_update().one()
    db.refresh(source, with_for_update=True)
    if has_newer_payslip_version(db, source):
        raise HTTPException(409, "Select the latest payslip version")
    reason = (body.correction_reason or "").strip() if body else ""
    if source.lifecycle_status == "published" and not reason:
        raise HTTPException(422, "A correction reason is required for a published payslip")
    request = CalculatePayrollRunRequest(payroll_run_code=run.payroll_run_code,
        employee_user_ids=[source.job_code], payment_date=(body.payment_date if body and body.payment_date else source.payment_date))
    result = calculate_payroll_run(db, payroll_run=run, payroll_admin=actor, calculation_request=request, replacement=source, correction_reason=reason or None)
    if result.failed_employees:
        raise HTTPException(503, result.failed_employees[0]["reason"])
    return {"generated_payslip_count": result.generated_payslip_count, "skipped_employees": result.skipped_employees,
            "failed_employees": result.failed_employees}


@router.post("/payslips/{payslip_code}/recover-pdf")
def recover_payslip_pdf(payslip_code: UUID, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    return recover_published_payslip(db, payslip_code=payslip_code, actor=actor)
