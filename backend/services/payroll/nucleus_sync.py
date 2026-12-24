"""Queue published metadata with the publication transaction and deliver it safely."""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from database import SessionLocal
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.payslips import nc_payslip
from services.nucleus import NucleusError, nucleus_request
from services.payroll.audit import record_payroll_event
from services.payroll.timing import timed_operation

logger = logging.getLogger(__name__)
METADATA_CONCURRENCY = max(1, min(8, int(os.getenv("PAYROLL_METADATA_CONCURRENCY", "4"))))


def queue_publication(db, payslip: nc_payslip, *, employee=None) -> None:
    provider = payslip.payslip_storage_provider
    if not ((provider == "s3" and payslip.payslip_s3_object_key)
            or (provider == "google_drive" and payslip.payslip_drive_file_id)):
        raise HTTPException(status_code=409, detail="A private S3 or Google Drive PDF is required for Nucleus publication")
    if employee is None:
        employee = db.get(nc_EmployeeDetails, payslip.job_code)
    if employee is None or employee.user_id != payslip.job_code:
        raise HTTPException(status_code=409, detail="Payslip is missing its payroll employee profile")
    if employee.is_demo:
        raise HTTPException(status_code=409, detail="Demo payslips cannot be published to Nucleus")
    db.add(PayslipNucleusSync(
        payslip_code=payslip.payslip_code,
        payload={
            "employee_code": employee.employee_code, "pay_period": payslip.pay_period,
            "payslip_name": payslip.payslip_name,
            "storage_provider": provider,
            "drive_file_id": payslip.payslip_drive_file_id,
            "s3_object_key": payslip.payslip_s3_object_key,
            "version": payslip.version,
        },
    ))


def _submit(row: PayslipNucleusSync, predecessor: UUID | None) -> UUID:
    payload = dict(row.payload)
    if predecessor is not None:
        payload["supersedes_payslip_code"] = str(predecessor)
    key = f"payroll-payslip:{row.payslip_code}"
    if row.delivery_generation:
        key += f":retry:{row.delivery_generation}"
    result = nucleus_request("payslips", {
        "idempotency_key": key,
        "payslips": [payload],
    })
    try:
        outcome, = result["rows"]
        if outcome["status"] == "rejected":
            reason = str(outcome.get("error_code") or "row_rejected")[:120]
            raise NucleusError(f"Nucleus rejected metadata ({reason})", retryable=False, rejection_confirmed=True)
        if outcome["status"] == "accepted":
            return UUID(outcome["payslip_code"])
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    raise NucleusError("Nucleus returned an invalid publication receipt")


def publication_predecessor(db, supersedes: UUID | None) -> PayslipNucleusSync | None:
    """Find the earlier version queued for publication, skipping unpublished drafts."""
    while supersedes is not None:
        earlier = db.get(PayslipNucleusSync, supersedes)
        if earlier is not None:
            return earlier
        previous = db.get(nc_payslip, supersedes)
        supersedes = previous.supersedes_payslip_code if previous else None
    return None


def delivery_status(row):
    return {"status": row.status, "attempts": row.attempts,
            "nucleus_payslip_code": row.nucleus_payslip_code, "last_error": row.last_error,
            "last_attempt_at": row.last_attempt_at, "sent_at": row.sent_at,
            "next_attempt_at": row.next_attempt_at if row.status == "pending" else None}


def retry_failed_delivery(db, *, payslip_code, actor):
    row = db.get(PayslipNucleusSync, payslip_code, with_for_update=True)
    slip = db.get(nc_payslip, payslip_code)
    if row is None or slip is None or slip.lifecycle_status != "published":
        raise HTTPException(404, "No published Nucleus delivery found for this payslip")
    if row.status == "pending":
        return delivery_status(row)
    if row.status == "sent":
        raise HTTPException(409, "Payslip metadata has already been sent")

    previous = publication_predecessor(db, slip.supersedes_payslip_code)
    if previous is not None and previous.status == "failed":
        raise HTTPException(409, "Retry the failed previous published version first")

    # A known row rejection is cached by Nucleus under the old key. Only this
    # outcome warrants a new key. A timeout leaves the same key in place.
    if row.retry_requires_new_key:
        row.delivery_generation += 1
        row.retry_requires_new_key = False
    row.status = "pending"
    row.next_attempt_at = datetime.now(timezone.utc)
    row.last_error = None
    record_payroll_event(db, actor_user_id=actor.user_id, action="payslip_delivery_retried",
                         payroll_run_code=slip.payroll_run_code, payslip_code=slip.payslip_code,
                         employee_user_id=slip.job_code, details={"pay_period": slip.pay_period, "version": slip.version})
    db.commit()
    return delivery_status(row)


def _deliver_one() -> bool:
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        entry = db.execute(
            select(PayslipNucleusSync, nc_payslip.supersedes_payslip_code)
            .join(nc_payslip, nc_payslip.payslip_code == PayslipNucleusSync.payslip_code)
            .where(PayslipNucleusSync.status == "pending", PayslipNucleusSync.next_attempt_at <= now)
            .order_by(PayslipNucleusSync.next_attempt_at, PayslipNucleusSync.payslip_code)
            .limit(1)
            .with_for_update(of=PayslipNucleusSync, skip_locked=True)
        ).one_or_none()
        if entry is None:
            return False
        row, supersedes = entry
        predecessor = None
        earlier = publication_predecessor(db, supersedes)
        if earlier is not None:
            if earlier.status == "pending":
                row.next_attempt_at = now + timedelta(seconds=15)
                return True
            if earlier.status == "failed":
                row.status = "failed"
                row.last_error = "Previous version was rejected by Nucleus"
                return True
            predecessor = earlier.nucleus_payslip_code
        row.attempts += 1
        row.last_attempt_at = datetime.now(timezone.utc)
        try:
            with timed_operation("nucleus_metadata_delivery", attempt=row.attempts):
                row.nucleus_payslip_code = _submit(row, predecessor)
        except NucleusError as exc:
            row.last_error = str(exc)
            if exc.retryable:
                row.next_attempt_at = now + timedelta(seconds=min(15 * 2 ** min(row.attempts, 6), 900))
            else:
                row.status = "failed"
                row.retry_requires_new_key = exc.rejection_confirmed
        else:
            row.status = "sent"
            row.last_error = None
            row.sent_at = datetime.now(timezone.utc)
            row.retry_requires_new_key = False
        return True


async def _drain_delivery_queue(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if not await asyncio.to_thread(_deliver_one):
                return
        except Exception:
            logger.exception("Payroll publication sync iteration failed")
            return


async def run_publication_sync(stop: asyncio.Event) -> None:
    """Drain active deliveries concurrently and use a single idle poll."""
    while not stop.is_set():
        try:
            # Use the first delivery as the queue probe. Spin up concurrent
            # drainers only when there is work, avoiding four idle DB queries.
            if await asyncio.to_thread(_deliver_one):
                await asyncio.gather(*(_drain_delivery_queue(stop) for _ in range(METADATA_CONCURRENCY)))
                continue
        except Exception:
            logger.exception("Payroll publication sync iteration failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass
