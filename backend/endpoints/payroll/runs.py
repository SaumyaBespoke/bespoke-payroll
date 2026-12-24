"""HTTP endpoints for Payroll Admin monthly payroll runs."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

import security
from database import get_db
from models.payroll.audit import nc_payroll_audit_event
from models.employeeDetails import nc_EmployeeDetails
from models.user import nc_user
from models.payroll.runs import nc_payroll_run
from models.payroll.payslips import nc_payslip
from schemas.payroll.runs import (
    CalculatePayrollRunRequest, CalculatePayrollRunResponse,
    CreatePayrollRunRequest, CreatePayrollRunResponse,
    MissingPayrollEmployeeItem, PayrollAuditEventItem, PayrollAuditEventListResponse,
    PayrollRunCompletenessResponse, PayrollRunItem, PayrollRunListResponse,
    PayrollRunSummaryResponse, PublishPayrollRunRequest, PublishPayrollRunResponse,
)
from services.payroll.audit import record_payroll_event
from services.payroll.calculation import calculate_payroll_run
from services.payroll.orchestration_view import cleanup_finished_generation_jobs
from services.payroll.workflow import payroll_run_completeness, publish_payroll_run
from services.payroll.access import require_payslip_workflow_operator
from services.payroll.payslip_versions import latest_payslip_version_filter


router = APIRouter()


def _run_item(payroll_run: nc_payroll_run) -> PayrollRunItem:
    return PayrollRunItem(
        payroll_run_code=str(payroll_run.payroll_run_code), pay_period=payroll_run.pay_period,
        lifecycle_status=payroll_run.lifecycle_status, created_at=payroll_run.created_at,
        published_at=payroll_run.published_at,
    )


def _locked_payroll_run(db: Session, payroll_run_code: UUID) -> nc_payroll_run:
    payroll_run = db.query(nc_payroll_run).filter(
        nc_payroll_run.payroll_run_code == payroll_run_code
    ).with_for_update().first()
    if not payroll_run:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    return payroll_run


@router.post("/createPayrollRun", response_model=CreatePayrollRunResponse, status_code=status.HTTP_201_CREATED)
def createPayrollRun(payroll_run_request: CreatePayrollRunRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Start one Payroll Admin workspace for a monthly pay period."""
    payroll_admin = require_payslip_workflow_operator(current_user, db)
    payroll_run = nc_payroll_run(pay_period=payroll_run_request.pay_period, lifecycle_status="preparing", created_by=payroll_admin.user_id)
    try:
        db.add(payroll_run)
        db.flush()
        record_payroll_event(db, actor_user_id=payroll_admin.user_id, action="payroll_run_created", payroll_run_code=payroll_run.payroll_run_code, details={"pay_period": payroll_run.pay_period})
        db.commit()
        db.refresh(payroll_run)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A payroll run already exists for this pay period")
    except SQLAlchemyError:
        db.rollback()
        raise
    return CreatePayrollRunResponse(status="success", message="Payroll run created successfully", payroll_run=_run_item(payroll_run))


@router.get("/getPayrollRuns", response_model=PayrollRunListResponse)
def getPayrollRuns(
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    lifecycle_status: str | None = Query(default=None, pattern=r"^(preparing|partially_published|published)$"),
    offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100),
):
    """List monthly payroll workspaces for Payroll Admin."""
    require_payslip_workflow_operator(current_user, db)
    query = db.query(nc_payroll_run)
    if lifecycle_status:
        query = query.filter(nc_payroll_run.lifecycle_status == lifecycle_status)
    total = query.count()
    payroll_runs = query.order_by(nc_payroll_run.pay_period.desc()).offset(offset).limit(limit).all()
    return PayrollRunListResponse(status="success", message="Payroll runs fetched successfully", total=total, offset=offset, limit=limit, payroll_runs=[_run_item(item) for item in payroll_runs])


@router.post("/calculatePayrollRun", response_model=CalculatePayrollRunResponse, status_code=status.HTTP_201_CREATED)
def calculatePayrollRun(calculation_request: CalculatePayrollRunRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Create first-time draft payslips from saved salary structures.

    A completed month may accept explicitly selected employees who do not yet
    have a payslip. It never recalculates existing payslips in that month.
    """
    payroll_admin = require_payslip_workflow_operator(current_user, db)
    payroll_run = _locked_payroll_run(db, calculation_request.payroll_run_code)
    if payroll_run.lifecycle_status not in ("preparing", "partially_published", "published"):
        raise HTTPException(status_code=409, detail="This payroll run cannot accept additional payslips")
    if payroll_run.lifecycle_status == "published" and not calculation_request.employee_user_ids:
        raise HTTPException(
            status_code=409,
            detail="Select one or more employees when adding payslips to a published payroll run",
        )
    result = calculate_payroll_run(db, payroll_run=payroll_run, payroll_admin=payroll_admin, calculation_request=calculation_request)
    if result.generated_payslip_count:
        cleanup_finished_generation_jobs(db, payroll_run.pay_period)
    return CalculatePayrollRunResponse(
        status="success",
        message="Draft payslips and PDFs generated successfully",
        payroll_run_code=str(payroll_run.payroll_run_code),
        pay_period=payroll_run.pay_period,
        generated_payslip_count=result.generated_payslip_count,
        skipped_employees=result.skipped_employees,
        failed_employees=result.failed_employees,
    )


@router.get("/getPayrollRunSummary", response_model=PayrollRunSummaryResponse)
def getPayrollRunSummary(payroll_run_code: UUID = Query(...), current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Return Payroll Admin totals and lifecycle counts for one payroll month."""
    require_payslip_workflow_operator(current_user, db)
    payroll_run = db.query(nc_payroll_run).filter(nc_payroll_run.payroll_run_code == payroll_run_code).first()
    if not payroll_run:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    rows = db.query(
        nc_payslip.lifecycle_status, func.count(nc_payslip.payslip_code),
    ).filter(
        nc_payslip.payroll_run_code == payroll_run.payroll_run_code,
        latest_payslip_version_filter(),
    ).group_by(nc_payslip.lifecycle_status).all()
    status_counts = {row[0]: row[1] for row in rows}
    published_totals = db.query(
        func.count(nc_payslip.payslip_code),
        func.coalesce(func.sum(nc_payslip.gross_earnings), 0),
        func.coalesce(func.sum(nc_payslip.total_deductions), 0),
        func.coalesce(func.sum(nc_payslip.net_pay), 0),
    ).filter(
        nc_payslip.payroll_run_code == payroll_run.payroll_run_code,
        nc_payslip.lifecycle_status == "published",
        latest_payslip_version_filter(published_only=True),
    ).one()
    return PayrollRunSummaryResponse(
        status="success", message="Payroll run summary fetched successfully", payroll_run_code=str(payroll_run.payroll_run_code),
        pay_period=payroll_run.pay_period, lifecycle_status=payroll_run.lifecycle_status, total_payslips=sum(status_counts.values()),
        draft_count=status_counts.get("draft", 0), reviewed_count=status_counts.get("reviewed", 0),
        rejected_count=status_counts.get("rejected", 0), published_count=status_counts.get("published", 0),
        financial_published_payslip_count=int(published_totals[0]),
        # Financial totals deliberately show only the last published version
        # for each employee. Drafts/rejections are review work, not payroll
        # that has been paid or made visible to the employee.
        gross_earnings=Decimal(str(published_totals[1])),
        total_deductions=Decimal(str(published_totals[2])),
        net_pay=Decimal(str(published_totals[3])),
    )


# Directory sync and sensitive profile access have their own audit views.
DIRECTORY_ACTIONS = ("employee_directory_linked", "employee_directory_updated", "employee_deactivated", "employee_reactivated")
SECURITY_ACTIONS = ("employee_profile_viewed", "employee_identifiers_viewed", "staff_signed_in", "staff_signed_out", "payslip_pdf_viewed", "payslip_pdf_downloaded")


@router.get("/getPayrollAuditEvents", response_model=PayrollAuditEventListResponse)
def getPayrollAuditEvents(
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    payroll_run_code: UUID | None = Query(default=None), payslip_code: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None), date_to: date | None = Query(default=None),
    category: Literal["all", "payroll", "directory", "security"] = "all",
    search: str | None = Query(default=None, max_length=100),
    action: str | None = Query(default=None, max_length=80),
    offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100),
):
    """Read audit history, filtering before pagination and including related names."""
    require_payslip_workflow_operator(current_user, db)
    has_date_range = date_from is not None or date_to is not None
    if (date_from is None) != (date_to is None):
        raise HTTPException(422, "Provide both date_from and date_to when filtering audit events by date")
    if not payroll_run_code and not payslip_code and not has_date_range:
        raise HTTPException(422, "Provide payroll_run_code, payslip_code, or a date range to view payroll audit events")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "date_from must not be after date_to")

    event = nc_payroll_audit_event
    employee_id = func.coalesce(event.employee_user_id, nc_payslip.job_code)
    pay_period = func.coalesce(nc_payroll_run.pay_period, nc_payslip.pay_period, event.details["pay_period"].as_string())
    actor_name = func.concat_ws(" ", nc_user.firstName, nc_user.lastName)
    employee_name = func.concat_ws(" ", nc_EmployeeDetails.first_name, nc_EmployeeDetails.middle_name, nc_EmployeeDetails.last_name)
    query = (
        db.query(event, nc_user, nc_EmployeeDetails, pay_period, nc_payslip.version)
        .outerjoin(nc_user, nc_user.user_id == event.actor_user_id)
        .outerjoin(nc_payslip, nc_payslip.payslip_code == event.payslip_code)
        .outerjoin(nc_payroll_run, nc_payroll_run.payroll_run_code == event.payroll_run_code)
        .outerjoin(nc_EmployeeDetails, nc_EmployeeDetails.user_id == employee_id)
    )
    if payroll_run_code:
        query = query.filter(event.payroll_run_code == payroll_run_code)
    if payslip_code:
        query = query.filter(event.payslip_code == payslip_code)
    if date_from and date_to:
        start = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        query = query.filter(event.created_at >= start, event.created_at < end)
    if category == "payroll":
        query = query.filter(event.action.notin_(DIRECTORY_ACTIONS + SECURITY_ACTIONS))
    elif category == "directory":
        query = query.filter(event.action.in_(DIRECTORY_ACTIONS))
    elif category == "security":
        query = query.filter(event.action.in_(SECURITY_ACTIONS))
    if search and search.strip():
        value = search.strip()
        query = query.filter(or_(
            actor_name.icontains(value, autoescape=True),
            nc_user.emailID.icontains(value, autoescape=True),
            employee_name.icontains(value, autoescape=True),
            nc_EmployeeDetails.employee_code.icontains(value, autoescape=True),
            func.replace(event.action, "_", " ").icontains(value, autoescape=True),
            pay_period.icontains(value, autoescape=True),
            event.details["tax_year"].as_string().icontains(value, autoescape=True),
        ))
    actions = [row[0] for row in query.with_entities(event.action).distinct().order_by(event.action).all()]
    if action:
        query = query.filter(event.action == action)
    total = query.count()
    rows = query.order_by(event.created_at.desc(), event.audit_event_code.desc()).offset(offset).limit(limit).all()
    return PayrollAuditEventListResponse(
        status="success", message="Payroll audit events fetched successfully", total=total, offset=offset, limit=limit,
        available_actions=actions,
        audit_events=[PayrollAuditEventItem(
            audit_event_code=str(record.audit_event_code), action=record.action,
            payroll_run_code=str(record.payroll_run_code) if record.payroll_run_code else None,
            payslip_code=str(record.payslip_code) if record.payslip_code else None,
            employee_user_id=str(employee.user_id) if employee else None,
            actor_user_id=str(record.actor_user_id),
            actor_name=(" ".join(filter(None, (actor.firstName, actor.lastName))) or actor.emailID) if actor else None,
            employee_name=employee.full_name if employee else None,
            employee_code=employee.employee_code if employee else None,
            pay_period=period, payslip_version=version,
            details=record.details or {}, created_at=record.created_at,
        ) for record, actor, employee, period, version in rows],
    )


@router.get("/getPayrollRunCompleteness", response_model=PayrollRunCompletenessResponse)
def getPayrollRunCompleteness(
    payroll_run_code: UUID = Query(...), current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    missing_basis: str = Query(default="linked", pattern=r"^(linked|published)$"),
    offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100),
):
    """Report eligible employees who do not yet have a payslip in one payroll run."""
    require_payslip_workflow_operator(current_user, db)
    payroll_run = db.query(nc_payroll_run).filter(nc_payroll_run.payroll_run_code == payroll_run_code).first()
    if not payroll_run:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    result = payroll_run_completeness(db, payroll_run=payroll_run, missing_basis=missing_basis, offset=offset, limit=limit)
    return PayrollRunCompletenessResponse(
        status="success", message="Payroll run completeness fetched successfully", payroll_run_code=str(payroll_run.payroll_run_code), pay_period=payroll_run.pay_period,
        missing_basis=missing_basis, offset=offset,
        limit=limit, expected_employee_count=result["expected_employee_count"], linked_payslip_count=result["linked_payslip_count"],
        published_payslip_count=result["published_payslip_count"], missing_employee_count=result["missing_employee_count"],
        missing_employees=[MissingPayrollEmployeeItem(employee_user_id=str(employee.user_id), first_name=employee.first_name, last_name=employee.last_name) for employee in result["missing_employees"]],
    )


@router.post("/publishPayrollRun", response_model=PublishPayrollRunResponse)
def publishPayrollRun(
    publish_request: PublishPayrollRunRequest,
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
):
    """Publish every currently reviewed payslip in one payroll month atomically."""
    payroll_admin = require_payslip_workflow_operator(current_user, db)
    payroll_run = _locked_payroll_run(db, publish_request.payroll_run_code)
    if payroll_run.lifecycle_status not in ("preparing", "partially_published", "published"):
        raise HTTPException(status_code=409, detail="This payroll run cannot publish reviewed payslips")
    payslips, published_at = publish_payroll_run(db, payroll_run=payroll_run, payroll_admin=payroll_admin, payslip_codes=publish_request.payslip_codes)
    message = "Payroll run published successfully" if payroll_run.lifecycle_status == "published" else "Reviewed payslips published; payroll run remains open"
    return PublishPayrollRunResponse(status="success", message=message, payroll_run_code=str(payroll_run.payroll_run_code), lifecycle_status=payroll_run.lifecycle_status, published_payslip_count=len(payslips), published_at=published_at)
