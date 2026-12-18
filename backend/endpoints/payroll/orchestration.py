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
from models.payroll.runs import nc_payroll_run
from models.payroll.payslips import nc_payslip
from schemas.payroll.runs import CalculatePayrollRunRequest
from services.payroll.calculation import calculate_payroll_run
from services.payroll.payslip_versions import has_newer_payslip_version
from services.payroll.orchestration_view import approve_and_publish, generate_for_period, orchestration_snapshot

router = APIRouter()


class GenerateRequest(BaseModel):
    pay_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    payment_date: Optional[date] = None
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


@router.post("/orchestration/payroll/generate")
def payroll_orchestration_generate(
    body: GenerateRequest,
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Step 1: create the month's run if needed and generate draft payslip PDFs."""
    actor = require_payslip_workflow_operator(current_user, db)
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


@router.post("/payslips/{payslip_code}/regenerate")
def regenerate_draft(payslip_code: UUID, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    source = db.get(nc_payslip, payslip_code)
    if not source or not source.payroll_run_code:
        raise HTTPException(404, "Monthly payslip not found")
    run = db.query(nc_payroll_run).filter_by(payroll_run_code=source.payroll_run_code).with_for_update().one()
    db.refresh(source, with_for_update=True)
    if source.lifecycle_status == "published" or has_newer_payslip_version(db, source):
        raise HTTPException(409, "Select the latest unpublished payslip")
    request = CalculatePayrollRunRequest(payroll_run_code=run.payroll_run_code,
        employee_user_ids=[source.job_code], payment_date=source.payment_date)
    result = calculate_payroll_run(db, payroll_run=run, payroll_admin=actor, calculation_request=request, replacement=source)
    return {"generated_payslip_count": result.generated_payslip_count, "skipped_employees": result.skipped_employees}
