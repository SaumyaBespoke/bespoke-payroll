"""Employment Payslips orchestration: snapshot + one-click workflow actions.

Flow for one pay period:

    run created -> PDFs generated -> reviewed/approved -> published -> complete

``orchestration_snapshot`` reads everything the Super Admin screen shows.
``generate_for_period`` and ``approve_and_publish`` drive the flow with the
same services the Payroll Admin endpoints use, so audit events, PDF
generation, and publication checks stay identical.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID
import logging

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models.payroll.audit import nc_payroll_audit_event
from models.payroll.payslip_lines import nc_payslip_line
from models.payroll.payslips import nc_payslip
from models.payroll.runs import PayrollGenerationJob, nc_payroll_run
from models.user import nc_user
from models.employeeDetails import nc_EmployeeDetails
from schemas.payroll.runs import CalculatePayrollRunRequest
from services.payroll.audit import record_payroll_event
from services.payroll.calculation import calculate_payroll_run, eligible_payroll_employee_query, resolve_payment_date
from services.payroll.masking import admin_may_view_amounts, mask_amount
from services.payroll.payslip_versions import has_newer_payslip_version, latest_payslip_version_filter
from services.payroll.workflow import payroll_run_completeness, publish_payroll_run

STAGES = ("created", "generated", "reviewed", "published", "completed")
OPEN_RUN_STATES = ("preparing", "partially_published", "published")


def build_stages(
    *, run_status: str, created_at, published_at, expected: int, counts: dict
) -> list[dict]:
    """Pure stage derivation so it can be tested without a database."""
    total = sum(counts.values())
    reviewed = counts.get("reviewed", 0) + counts.get("published", 0)
    published = counts.get("published", 0)
    rejected = counts.get("rejected", 0)
    target = max(expected, total)

    def state(done: bool, started: bool) -> str:
        return "done" if done else ("active" if started else "pending")

    generated_done = total > 0 and total >= target
    reviewed_done = total > 0 and reviewed >= total and rejected == 0
    published_done = total > 0 and published >= total
    completed = run_status == "published" and published_done and published >= target
    return [
        {"key": "created", "label": "Run created", "state": "done", "count": None, "total": None, "at": created_at},
        {"key": "generated", "label": "PDFs generated", "state": state(generated_done, total > 0),
         "count": total, "total": target, "at": None},
        {"key": "reviewed", "label": "Reviewed & approved", "state": "attention" if rejected else state(reviewed_done, reviewed > 0),
         "count": reviewed, "total": total, "at": None, "rejected": rejected},
        {"key": "published", "label": "Published", "state": state(published_done, published > 0),
         "count": published, "total": total, "at": published_at},
        {"key": "completed", "label": "Completed", "state": "done" if completed else "pending",
         "count": None, "total": None, "at": published_at if completed else None},
    ]


def _status_counts(db, run_code) -> dict:
    return dict(
        db.query(nc_payslip.lifecycle_status, func.count(nc_payslip.payslip_code))
        .filter(nc_payslip.payroll_run_code == run_code, latest_payslip_version_filter())
        .group_by(nc_payslip.lifecycle_status)
        .all()
    )


def _run_item(run) -> dict:
    return {"payroll_run_code": str(run.payroll_run_code), "pay_period": run.pay_period,
            "lifecycle_status": run.lifecycle_status, "created_at": run.created_at,
            "published_at": run.published_at}


def _eligible_employees(db) -> list:
    return eligible_payroll_employee_query(db).all()


def orchestration_snapshot(db, *, payroll_run_code=None, payslip_limit: int = 200) -> dict:
    runs = db.query(nc_payroll_run).order_by(nc_payroll_run.pay_period.desc()).limit(12).all()
    eligible = _eligible_employees(db)
    base = {
        "runs": [_run_item(r) for r in runs],
        "eligible_employee_count": len(eligible),
        "eligible_employees": [
            {"user_id": str(u.user_id), "name": u.full_name, "employee_code": u.employee_code}
            for u in sorted(eligible, key=lambda u: (u.first_name, u.last_name))
        ],
    }
    selected = None
    if payroll_run_code:
        selected = next((r for r in runs if str(r.payroll_run_code) == str(payroll_run_code)), None)
        if selected is None:
            selected = db.query(nc_payroll_run).filter(nc_payroll_run.payroll_run_code == payroll_run_code).first()
    elif runs:
        selected = runs[0]
    if selected is None:
        return {**base, "run": None, "stages": [], "counts": {},
                "expected_employee_count": len(eligible), "missing_employee_count": len(eligible),
                "not_generated_count": len(eligible), "published_employee_count": 0,
                "payslips": [], "activity": []}

    counts = _status_counts(db, selected.payroll_run_code)
    completeness = payroll_run_completeness(db, payroll_run=selected, missing_basis="published", offset=0, limit=1)
    expected = int(completeness["expected_employee_count"])

    rows = (
        db.query(nc_payslip, nc_EmployeeDetails)
        .join(nc_EmployeeDetails, nc_EmployeeDetails.user_id == nc_payslip.job_code)
        .filter(nc_payslip.payroll_run_code == selected.payroll_run_code, latest_payslip_version_filter())
        .order_by(nc_EmployeeDetails.first_name.asc())
        .limit(payslip_limit)
        .all()
    )
    codes = [p.payslip_code for p, _ in rows]
    lines: dict = {}
    if codes:
        for line in db.query(nc_payslip_line).filter(nc_payslip_line.payslip_code.in_(codes)).all():
            lines.setdefault(line.payslip_code, {})[line.line_key] = line.amount
    def component(code, *keys):
        found = lines.get(code, {})
        for key in keys:
            if key in found:
                return found[key]
        return None

    events = (
        db.query(nc_payroll_audit_event, nc_user)
        .outerjoin(nc_user, nc_user.user_id == nc_payroll_audit_event.actor_user_id)
        .filter(nc_payroll_audit_event.payroll_run_code == selected.payroll_run_code)
        .order_by(nc_payroll_audit_event.created_at.desc())
        .limit(30)
        .all()
    )
    return {
        **base,
        "run": _run_item(selected),
        "stages": build_stages(run_status=selected.lifecycle_status, created_at=selected.created_at,
                               published_at=selected.published_at, expected=expected, counts=counts),
        "counts": {k: int(counts.get(k, 0)) for k in ("draft", "reviewed", "rejected", "published")},
        "expected_employee_count": expected,
        "missing_employee_count": int(completeness["missing_employee_count"]),
        "not_generated_count": expected - int(completeness["linked_payslip_count"]),
        "published_employee_count": int(completeness["published_payslip_count"]),
        "payslips": [
            {
                "payslip_code": str(p.payslip_code),
                "employee_name": u.full_name,
                "employee_code": u.employee_code,
                **_sheet_amounts(
                    p,
                    basic=component(p.payslip_code, "basic", "basic_salary"),
                    hra=component(p.payslip_code, "hra"),
                    special_allowance=component(p.payslip_code, "special_allowance"),
                ),
                "paid_days": p.paid_days,
                "lop_days": p.lop_days,
                "lifecycle_status": p.lifecycle_status,
                "rejection_reason": p.rejection_reason,
            }
            for p, u in rows
        ],
        "activity": [
            {
                "action": e.action,
                "created_at": e.created_at,
                "details": e.details or {},
                "actor": (" ".join(filter(None, [a.firstName, a.lastName])) if a is not None else None),
            }
            for e, a in events
        ],
    }


def _sheet_amounts(payslip, **components) -> dict:
    """Salary figures for the generation sheet.

    Real while the payslip is still under review (draft, reviewed, rejected);
    masked once it is published, because published figures belong to the
    employee alone. Same rule as the Payroll Admin review queue.
    """
    amounts = {
        **components,
        "gross_earnings": payslip.gross_earnings,
        "total_deductions": payslip.total_deductions,
        "net_pay": payslip.net_pay,
    }
    if admin_may_view_amounts(payslip):
        return {**amounts, "amounts_masked": False}
    return {**{key: mask_amount(value) for key, value in amounts.items()}, "amounts_masked": True}


def prune_finished_generation_jobs(db, pay_period=None):
    """Retain only unresolved, retryable failures from finished requests."""
    query = db.query(PayrollGenerationJob).filter(PayrollGenerationJob.status != "queued")
    if pay_period is not None:
        query = query.filter(PayrollGenerationJob.pay_period == pay_period)
    jobs = query.order_by(PayrollGenerationJob.created_at.desc(), PayrollGenerationJob.id.desc()).with_for_update(skip_locked=True).all()
    failures_by_job = {}
    ids_by_period = {}
    for job in jobs:
        result = job.result or {}
        failures = result.get("failed_employees") or []
        if job.status == "failed" and result.get("error"):
            failures = [{"employee_user_id": employee_id, "reason": result["error"]}
                        for employee_id in job.employee_user_ids]
        failures_by_job[job.id] = failures
        ids_by_period.setdefault(job.pay_period, set()).update(UUID(item["employee_user_id"]) for item in failures)

    generated_by_period = {}
    for period, ids in ids_by_period.items():
        generated_by_period[period] = {str(value) for value, in db.query(nc_payslip.job_code).filter(
            nc_payslip.pay_period == period, nc_payslip.job_code.in_(ids)).distinct().all()} if ids else set()

    removed = 0
    for job in jobs:
        # Newest failure for an employee wins. Older retries and employees
        # who already have a saved draft no longer need an operational record.
        resolved = generated_by_period[job.pay_period]
        remaining = []
        for item in failures_by_job[job.id]:
            employee_id = item["employee_user_id"]
            if employee_id not in resolved:
                remaining.append(item)
                resolved.add(employee_id)
        if not remaining:
            db.delete(job)
            removed += 1
        else:
            job.status = "failed"
            job.employee_user_ids = [item["employee_user_id"] for item in remaining]
            job.result = {"failed_employees": remaining}
    return removed


def cleanup_finished_generation_jobs(db, pay_period=None):
    """Clean retry records after independently committed payroll work."""
    try:
        prune_finished_generation_jobs(db, pay_period)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logging.getLogger(__name__).warning("Generation job cleanup failed; will retry", exc_info=True)


def generate_for_period(db, *, actor, pay_period: str, payment_date=None, employee_user_ids=None, cleanup_retry_jobs=True) -> dict:
    """Create the month's run if needed, then generate draft payslips + PDFs."""
    payment_date = resolve_payment_date(pay_period, payment_date)
    run = db.query(nc_payroll_run).filter(nc_payroll_run.pay_period == pay_period).with_for_update().first()
    if run is None:
        run = nc_payroll_run(pay_period=pay_period, lifecycle_status="preparing", created_by=actor.user_id)
        try:
            db.add(run)
            db.flush()
            record_payroll_event(db, actor_user_id=actor.user_id, action="payroll_run_created",
                                 payroll_run_code=run.payroll_run_code, details={"pay_period": pay_period})
            db.commit()
            db.refresh(run)
        except IntegrityError:
            db.rollback()
            run = db.query(nc_payroll_run).filter(nc_payroll_run.pay_period == pay_period).first()
        except SQLAlchemyError:
            db.rollback()
            raise
        run = db.query(nc_payroll_run).filter(
            nc_payroll_run.payroll_run_code == run.payroll_run_code
        ).with_for_update().first()
    if run.lifecycle_status not in OPEN_RUN_STATES:
        raise HTTPException(status_code=409, detail="This payroll run cannot accept payslips")

    if employee_user_ids is None:
        existing = {row[0] for row in db.query(nc_payslip.job_code).filter(
            nc_payslip.payroll_run_code == run.payroll_run_code).all()}
        missing = [u.user_id for u in _eligible_employees(db) if u.user_id not in existing]
        if not missing:
            db.rollback()
            return {"payroll_run_code": str(run.payroll_run_code), "pay_period": run.pay_period,
                    "generated_payslip_count": 0, "skipped_employees": [], "failed_employees": [],
                    "message": "Every eligible employee already has a payslip for this period"}
        employee_user_ids = missing if existing else None
    request = CalculatePayrollRunRequest(
        payroll_run_code=run.payroll_run_code,
        payment_date=payment_date,
        employee_user_ids=employee_user_ids,
    )
    result = calculate_payroll_run(db, payroll_run=run, payroll_admin=actor, calculation_request=request)
    if cleanup_retry_jobs and result.generated_payslip_count:
        cleanup_finished_generation_jobs(db, pay_period)
    return {"payroll_run_code": str(run.payroll_run_code), "pay_period": run.pay_period,
            "generated_payslip_count": result.generated_payslip_count,
            "skipped_employees": result.skipped_employees,
            "failed_employees": result.failed_employees,
            "message": "Draft payslips and PDFs generated"}


def approve_and_publish(db, *, actor, payroll_run_code, payslip_codes=None) -> dict:
    """Approve and publish the exact selection, or all eligible drafts by default."""
    run = db.query(nc_payroll_run).filter(
        nc_payroll_run.payroll_run_code == payroll_run_code).with_for_update().first()
    if run is None:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    if run.lifecycle_status not in OPEN_RUN_STATES:
        raise HTTPException(status_code=409, detail="This payroll run cannot publish payslips")

    query = db.query(nc_payslip).filter(
        nc_payslip.payroll_run_code == run.payroll_run_code,
        nc_payslip.lifecycle_status == "draft",
    )
    if payslip_codes is not None:
        query = query.filter(nc_payslip.payslip_code.in_(payslip_codes))
    if payslip_codes is not None:
        current = db.query(nc_payslip).filter(
            nc_payslip.payroll_run_code == run.payroll_run_code,
            nc_payslip.payslip_code.in_(payslip_codes),
            nc_payslip.lifecycle_status.in_(("draft", "reviewed")),
            latest_payslip_version_filter(),
        ).all()
        if len(current) != len(set(payslip_codes)):
            raise HTTPException(409, "Select only current draft or reviewed payslips from this run")
    now = datetime.now(timezone.utc)
    approved = 0
    try:
        for payslip in query.with_for_update().all():
            if has_newer_payslip_version(db, payslip):
                continue
            payslip.lifecycle_status = "reviewed"
            payslip.reviewed_by = actor.user_id
            payslip.reviewed_at = now
            payslip.updated_by = actor.user_id
            payslip.updated_at = now
            record_payroll_event(db, actor_user_id=actor.user_id, action="payslip_reviewed",
                                 payroll_run_code=run.payroll_run_code, payslip_code=payslip.payslip_code,
                                 employee_user_id=payslip.job_code,
                                 details={"pay_period": payslip.pay_period, "version": payslip.version,
                                          "via": "orchestration"})
            approved += 1
        db.flush()
    except SQLAlchemyError:
        db.rollback()
        raise
    payslips, published_at = publish_payroll_run(db, payroll_run=run, payroll_admin=actor, payslip_codes=payslip_codes)
    return {
        "payroll_run_code": str(run.payroll_run_code), "pay_period": run.pay_period,
        "approved_count": approved, "published_count": len(payslips),
        "lifecycle_status": run.lifecycle_status, "published_at": published_at,
    }
