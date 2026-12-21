"""Queue published metadata with the publication transaction and deliver it safely."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from database import SessionLocal
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.payslips import nc_payslip
from services.nucleus import NucleusError, nucleus_request

logger = logging.getLogger(__name__)


def queue_publication(db, payslip: nc_payslip) -> None:
    provider = payslip.payslip_storage_provider
    if not ((provider == "s3" and payslip.payslip_s3_object_key)
            or (provider == "google_drive" and payslip.payslip_drive_file_id)):
        raise HTTPException(status_code=409, detail="A private S3 or Google Drive PDF is required for Nucleus publication")
    employee = db.get(nc_EmployeeDetails, payslip.job_code)
    if employee is None:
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
    result = nucleus_request("payslips", {
        "idempotency_key": f"payroll-payslip:{row.payslip_code}",
        "payslips": [payload],
    })
    try:
        outcome, = result["rows"]
        if outcome["status"] == "rejected":
            reason = str(outcome.get("error_code") or "row_rejected")[:120]
            raise NucleusError(f"Nucleus rejected metadata ({reason})", retryable=False)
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
        try:
            row.nucleus_payslip_code = _submit(row, predecessor)
        except NucleusError as exc:
            row.last_error = str(exc)
            if exc.retryable:
                row.next_attempt_at = now + timedelta(seconds=min(15 * 2 ** min(row.attempts, 6), 900))
            else:
                row.status = "failed"
        else:
            row.status = "sent"
            row.last_error = None
        return True


async def run_publication_sync(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await asyncio.to_thread(_deliver_one):
                continue
        except Exception:
            logger.exception("Payroll publication sync iteration failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass
