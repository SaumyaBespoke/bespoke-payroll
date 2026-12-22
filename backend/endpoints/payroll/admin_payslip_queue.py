"""Payroll Admin payslip queue and private PDF download endpoints."""

from decimal import Decimal
from uuid import UUID
from typing import Literal

from fastapi import Request, Response, APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import security
from database import get_db
from models.payroll.payslips import nc_payslip
from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.runs import nc_payroll_run
from models.employeeDetails import nc_EmployeeDetails
from schemas.payroll.payslips import (
    AdminPayslipListItem,
    AdminPayslipListResponse,
    MissingPayslipDocumentItem,
    MissingPayslipDocumentResponse,
    UnreadablePayslipDocumentItem,
    UnreadablePayslipDocumentResponse,
)
from services.payroll.masking import admin_may_view_amounts, mask_amount
from services.payroll.payslip_documents import serve_payslip_pdf
from services.payroll.missing_documents import list_payslips_missing_documents
from services.payroll.storage_reconciliation import list_payslips_unreadable_documents
from services.payroll.access import require_payslip_workflow_operator, require_active_payroll_admin
from services.payroll.audit import record_payroll_event
from services.payroll.nucleus_sync import retry_failed_deliveries
from services.payroll.report_export import payroll_report_rows, csv_report, excel_report
from services.payroll.payslip_versions import latest_payslip_version_filter


router = APIRouter()


def _queue_item(payslip, employee, delivery, is_payroll_admin):
    return AdminPayslipListItem(
        payslip_code=str(payslip.payslip_code), employee_user_id=str(employee.user_id),
        employee_first_name=employee.first_name, employee_last_name=employee.last_name,
        pay_period=payslip.pay_period, payslip_name=payslip.payslip_name,
        lifecycle_status=payslip.lifecycle_status, version=payslip.version,
        created_at=payslip.created_at, reviewed_at=payslip.reviewed_at,
        rejected_at=payslip.rejected_at, rejection_reason=payslip.rejection_reason,
        published_at=payslip.published_at,
        delivery_status=delivery.status if delivery else None,
        delivery_attempts=delivery.attempts if delivery else None,
        delivery_error=delivery.last_error if delivery else None,
        delivery_last_attempt_at=delivery.last_attempt_at if delivery else None,
        delivery_sent_at=delivery.sent_at if delivery else None,
        can_view_pdf=is_payroll_admin or admin_may_view_amounts(payslip),
        **_queue_amounts(payslip),
    )


def _published_payslips(db, pay_period, search):
    query = db.query(nc_payslip, nc_EmployeeDetails, PayslipNucleusSync).join(
        nc_EmployeeDetails, nc_EmployeeDetails.user_id == nc_payslip.job_code,
    ).outerjoin(PayslipNucleusSync, PayslipNucleusSync.payslip_code == nc_payslip.payslip_code).filter(nc_payslip.lifecycle_status == "published")
    if pay_period:
        query = query.filter(nc_payslip.pay_period == pay_period)
    if search:
        query = query.filter(or_(nc_EmployeeDetails.employee_code.icontains(search, autoescape=True), func.concat_ws(" ", nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name).icontains(search, autoescape=True)))
    return query


@router.get("/getPublishedPayslips")
def get_published_payslips(
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    pay_period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    search: str | None = Query(default=None, max_length=150),
    offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
):
    require_active_payroll_admin(current_user, db)
    query = _published_payslips(db, pay_period, search)
    # Count over the whole selection, not only the page being shown.
    deliveries = dict(query.with_entities(PayslipNucleusSync.status, func.count(nc_payslip.payslip_code)).group_by(PayslipNucleusSync.status).all())
    total = sum(deliveries.values())
    rows = query.order_by(nc_payslip.pay_period.desc(), nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name, nc_payslip.version.desc(), nc_payslip.payslip_code).offset(offset).limit(limit).all()
    return {"total": total, "failed_delivery_count": deliveries.get("failed", 0), "pending_delivery_count": deliveries.get("pending", 0),
            "payslips": [_queue_item(payslip, employee, delivery, True) for payslip, employee, delivery in rows]}


@router.post("/retryFailedDeliveries")
def retry_all_failed_deliveries(
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    pay_period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    search: str | None = Query(default=None, max_length=150),
):
    """Retry every failed Nucleus delivery matching the published payslip filters."""
    actor = require_active_payroll_admin(current_user, db)
    codes = _published_payslips(db, pay_period, search).with_entities(nc_payslip.payslip_code)
    return {"retried_count": retry_failed_deliveries(db, payslip_codes=codes, actor=actor)}


@router.get("/getAdminPayslips", response_model=AdminPayslipListResponse)
def getAdminPayslips(
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
    payroll_run_code: UUID = Query(...),
    lifecycle_status: str | None = Query(default=None, pattern=r"^(draft|reviewed|rejected|published)$"),
    include_history: bool = Query(default=False),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    """Return a Payroll Admin's payslip queue for one selected monthly run."""
    operator = require_payslip_workflow_operator(current_user, db)
    is_payroll_admin = operator.accessLevel == security.PAYROLL_ADMIN_ACCESS_LEVEL
    payroll_run = db.query(nc_payroll_run).filter(nc_payroll_run.payroll_run_code == payroll_run_code).first()
    if not payroll_run:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    latest_version_filter = latest_payslip_version_filter()
    queue_filter = [] if include_history else [latest_version_filter]
    status_counts = dict(
        db.query(nc_payslip.lifecycle_status, func.count(nc_payslip.payslip_code))
        .filter(nc_payslip.payroll_run_code == payroll_run_code, *queue_filter)
        .group_by(nc_payslip.lifecycle_status)
        .all()
    )
    query = db.query(nc_payslip, nc_EmployeeDetails, PayslipNucleusSync).join(
        nc_EmployeeDetails, nc_EmployeeDetails.user_id == nc_payslip.job_code
    ).outerjoin(PayslipNucleusSync, PayslipNucleusSync.payslip_code == nc_payslip.payslip_code).filter(
        nc_payslip.payroll_run_code == payroll_run_code, *queue_filter
    )
    if lifecycle_status:
        query = query.filter(nc_payslip.lifecycle_status == lifecycle_status)
    total = query.count()
    rows = query.order_by(nc_payslip.created_at.desc(), nc_payslip.payslip_code.desc()).offset(offset).limit(limit).all()
    return AdminPayslipListResponse(
        status="success", message="Payroll Admin payslip queue fetched successfully",
        payroll_run_code=str(payroll_run.payroll_run_code), pay_period=payroll_run.pay_period,
        total=total, offset=offset, limit=limit, draft_count=status_counts.get("draft", 0),
        reviewed_count=status_counts.get("reviewed", 0), rejected_count=status_counts.get("rejected", 0),
        published_count=status_counts.get("published", 0),
        can_export=is_payroll_admin,
        published_export_count=db.query(nc_payslip).filter(
            nc_payslip.payroll_run_code == payroll_run_code, nc_payslip.lifecycle_status == "published",
            latest_payslip_version_filter(published_only=True),
        ).count() if is_payroll_admin else 0,
        payslips=[_queue_item(payslip, employee, delivery, is_payroll_admin) for payslip, employee, delivery in rows],
    )


def _queue_amounts(payslip) -> dict:
    """Real figures while a payslip is under review; masked once published."""
    if admin_may_view_amounts(payslip):
        return {
            "gross_earnings": _money(payslip.gross_earnings),
            "total_deductions": _money(payslip.total_deductions),
            "net_pay": _money(payslip.net_pay),
            "amounts_masked": False,
        }
    return {
        "gross_earnings": mask_amount(payslip.gross_earnings),
        "total_deductions": mask_amount(payslip.total_deductions),
        "net_pay": mask_amount(payslip.net_pay),
        "amounts_masked": True,
    }


def _money(value):
    return None if value is None else format(Decimal(str(value)), "f")


@router.get("/viewAdminPayslip")
@router.get("/downloadAdminPayslip")
def downloadAdminPayslip(
    request: Request,
    payslip_code: UUID = Query(...),
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Serve a payslip privately, with published access restricted to Payroll Admins."""
    admin = require_payslip_workflow_operator(current_user, db)
    payslip = db.get(nc_payslip, payslip_code)
    if not payslip:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if payslip.lifecycle_status == "published":
        require_active_payroll_admin(current_user, db)
    inline = request.url.path.endswith("/viewAdminPayslip")
    response = serve_payslip_pdf(payslip, inline=inline)
    record_payroll_event(
        db, actor_user_id=admin.user_id,
        action="payslip_pdf_viewed" if inline else "payslip_pdf_downloaded",
        payroll_run_code=payslip.payroll_run_code, payslip_code=payslip.payslip_code,
        employee_user_id=payslip.job_code,
        details={"pay_period": payslip.pay_period, "version": payslip.version},
    )
    db.commit()
    return response


@router.get("/exportPayrollReport")
def export_payroll_report(
    payroll_run_code: UUID, file_format: Literal["csv", "xlsx"],
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
):
    """Export the latest published Nucleus metadata per employee for this run."""
    admin = require_active_payroll_admin(current_user, db)
    run = db.get(nc_payroll_run, payroll_run_code)
    if not run:
        raise HTTPException(404, "Payroll run not found")
    rows = payroll_report_rows(db, run.payroll_run_code)
    if not rows:
        raise HTTPException(409, "No published payslips available for metadata export")
    content = csv_report(rows) if file_format == "csv" else excel_report(rows)
    media_type = "text/csv; charset=utf-8" if file_format == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    record_payroll_event(
        db, actor_user_id=admin.user_id, action="payroll_report_exported",
        payroll_run_code=run.payroll_run_code,
        details={"pay_period": run.pay_period, "format": file_format, "employee_count": len(rows)},
    )
    db.commit()
    return Response(content=content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="payslip-metadata-{run.pay_period}.{file_format}"',
        "Cache-Control": "no-store, private",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/listPayslipsMissingDocuments", response_model=MissingPayslipDocumentResponse)
def listPayslipsMissingDocuments(
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
    pay_period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    lifecycle_status: str | None = Query(
        default=None,
        pattern=r"^(draft|reviewed|rejected|published)$",
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    """Report payslips that have no stored PDF. Does not regenerate files."""
    require_payslip_workflow_operator(current_user, db)
    result = list_payslips_missing_documents(
        db,
        pay_period=pay_period,
        lifecycle_status=lifecycle_status,
        offset=offset,
        limit=limit,
    )
    return MissingPayslipDocumentResponse(
        status="success",
        message="Payslips missing documents listed successfully",
        total=result["total"],
        offset=result["offset"],
        limit=result["limit"],
        missing_count=result["missing_count"],
        payslips=[MissingPayslipDocumentItem(**item) for item in result["payslips"]],
    )


@router.get("/listPayslipsUnreadableDocuments", response_model=UnreadablePayslipDocumentResponse)
def listPayslipsUnreadableDocuments(
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
    pay_period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    lifecycle_status: str | None = Query(
        default=None,
        pattern=r"^(draft|reviewed|rejected|published)$",
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    """Report payslips whose locator no longer resolves. Does not delete files."""
    require_payslip_workflow_operator(current_user, db)
    result = list_payslips_unreadable_documents(
        db,
        pay_period=pay_period,
        lifecycle_status=lifecycle_status,
        offset=offset,
        limit=limit,
    )
    return UnreadablePayslipDocumentResponse(
        status="success",
        message="Payslips with unreadable documents listed successfully",
        total=result["total"],
        offset=result["offset"],
        limit=result["limit"],
        unreadable_count=result["unreadable_count"],
        payslips=[
            UnreadablePayslipDocumentItem(
                payslip_code=item["payslip_code"],
                employee_user_id=item.get("employee_user_id"),
                pay_period=item.get("pay_period"),
                lifecycle_status=item["lifecycle_status"],
                version=item["version"],
                payslip_storage_provider=item.get("payslip_storage_provider"),
                reason=item["reason"],
            )
            for item in result["payslips"]
        ],
    )
