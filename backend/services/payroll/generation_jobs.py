"""Durable generation requests processed by the existing background worker."""
import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from database import SessionLocal
from models.payroll.runs import PayrollGenerationJob
from models.payroll.payslips import nc_payslip
from models.user import nc_user
from services.payroll.access import PAYSLIP_WORKFLOW_LEVELS
from services.payroll.calculation import eligible_payroll_employee_query, resolve_payment_date
from services.payroll.orchestration_view import generate_for_period, prune_finished_generation_jobs, cleanup_finished_generation_jobs
from services.payroll.storage.coordination import claim_session_lock

logger = logging.getLogger(__name__)


def enqueue_generation(db, *, actor, pay_period, payment_date, employee_user_ids):
    payment_date = resolve_payment_date(pay_period, payment_date)
    ids = employee_user_ids if employee_user_ids is not None else [
        employee.user_id for employee in eligible_payroll_employee_query(db).all()
    ]
    if not ids:
        raise HTTPException(409, "No active employees are available")
    if len(ids) > 1000:
        raise HTTPException(422, "Select up to 1,000 employees per generation request")
    existing_ids = {employee_id for employee_id, in db.query(nc_payslip.job_code).filter(
        nc_payslip.pay_period == pay_period, nc_payslip.job_code.in_(ids)).distinct().all()}
    ids = [employee_id for employee_id in dict.fromkeys(ids) if employee_id not in existing_ids]
    if not ids:
        raise HTTPException(409, "All selected employees already have a payslip for this month")
    job = PayrollGenerationJob(pay_period=pay_period, payment_date=payment_date,
                               employee_user_ids=[str(value) for value in ids],
                               requested_by=actor.user_id)
    db.add(job)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A generation request is already queued for this month") from exc
    return {"job_id": str(job.id), "status": job.status}


def _generated_ids(db, pay_period, employee_ids):
    return {str(value) for value, in db.query(nc_payslip.job_code).filter(
        nc_payslip.pay_period == pay_period, nc_payslip.job_code.in_(employee_ids)).distinct().all()}


def latest_generation_job(db, pay_period):
    job = db.query(PayrollGenerationJob).filter_by(pay_period=pay_period).order_by(
        (PayrollGenerationJob.status == "queued").desc(), PayrollGenerationJob.created_at.desc(),
        PayrollGenerationJob.id.desc()).first()
    if job is None:
        return None
    # Only an active job needs a live count of completed drafts.
    generated_ids = sorted(_generated_ids(db, pay_period, [UUID(value) for value in job.employee_user_ids])) if job.status == "queued" else []
    return {"job_id": str(job.id), "status": job.status, "employee_user_ids": job.employee_user_ids,
            "generated_employee_ids": generated_ids, "payment_date": job.payment_date.isoformat(),
            "result": job.result}


def _process_claimed_job(job_id):
    with SessionLocal() as db:
        job = db.get(PayrollGenerationJob, job_id)
        if job is None or job.status != "queued":
            return False
        requested_by = job.requested_by
        pay_period = job.pay_period
        payment_date = job.payment_date
        employee_ids = [UUID(value) for value in job.employee_user_ids]

    # A separate session-level job lock protects the request. The queue and
    # each payslip can commit independently; a crashed connection releases it.
    status = "completed"
    try:
        with SessionLocal() as db:
            actor = db.get(nc_user, requested_by)
            if not actor or actor.deleted or actor.status != 1 or actor.accessLevel not in PAYSLIP_WORKFLOW_LEVELS:
                raise HTTPException(403, "The requesting administrator is no longer active")
            result = generate_for_period(db, actor=actor, pay_period=pay_period,
                payment_date=payment_date, employee_user_ids=employee_ids, cleanup_retry_jobs=False)
    except HTTPException as exc:
        if exc.status_code == 409 and "already in progress" in str(exc.detail):
            return False
        status, result = "failed", {"error": str(exc.detail)}
    except Exception:
        logger.exception("Queued payroll generation failed")
        status, result = "failed", {"error": "Generation interrupted. Completed drafts were retained; retry the remaining employees."}

    with SessionLocal.begin() as db:
        job = db.get(PayrollGenerationJob, job_id)
        job.result = result
        job.status = status
        job.completed_at = datetime.now(timezone.utc)
        # Successful and skipped jobs need no retry record. Failed jobs keep
        # only the employees who still need a payslip and their failure reasons.
        prune_finished_generation_jobs(db, pay_period)
    return True


def process_generation_job():
    with SessionLocal() as db:
        job_ids = [value for value, in db.query(PayrollGenerationJob.id).filter_by(status="queued").order_by(
            PayrollGenerationJob.created_at).all()]
        db.rollback()
        for job_id in job_ids:
            with claim_session_lock(db, f"payroll-generation-job:{job_id}") as acquired:
                if acquired and _process_claimed_job(job_id):
                    return True
    return False


def cleanup_existing_generation_jobs():
    with SessionLocal() as db:
        cleanup_finished_generation_jobs(db)


async def run_generation_jobs(stop):
    await asyncio.to_thread(cleanup_existing_generation_jobs)
    while not stop.is_set():
        try:
            processed = await asyncio.to_thread(process_generation_job)
        except Exception:
            logger.exception("Payroll generation queue is temporarily unavailable")
            processed = False
        if not processed:
            try:
                await asyncio.wait_for(stop.wait(), timeout=2)
            except TimeoutError:
                pass
