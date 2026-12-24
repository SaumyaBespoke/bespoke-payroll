"""Persisted monthly draft generation. Uses a database row lock across workers."""

import asyncio
from calendar import monthrange
from datetime import date, datetime
import logging
from zoneinfo import ZoneInfo

from database import SessionLocal
from models.payroll.settings import PayrollSchedule
from models.user import nc_user
from models.employeeDetails import nc_EmployeeDetails
from services.payroll.orchestration_view import generate_for_period
import security

logger = logging.getLogger(__name__)


def local_today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def next_scheduled_date(day, today):
    candidate = today.replace(day=min(day, monthrange(today.year, today.month)[1]))
    if candidate >= today:
        return candidate
    following = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    return following.replace(day=min(day, monthrange(following.year, following.month)[1]))


def generate_due():
    today = local_today()
    with SessionLocal.begin() as control:
        schedule = control.query(PayrollSchedule).filter_by(id=1).with_for_update(skip_locked=True).first()
        if not schedule or not schedule.enabled or not schedule.next_date or schedule.next_date > today:
            return
        # Missed months require manual action. Recover this month's due date only.
        if schedule.next_date.strftime("%Y-%m") != today.strftime("%Y-%m"):
            due = today.replace(day=min(schedule.day_of_month, monthrange(today.year, today.month)[1]))
            if due > today:
                schedule.next_date = due
                return
        # Recover a missed day within the current month.
        period = today.strftime("%Y-%m")
        if schedule.last_period == period:
            schedule.next_date = next_scheduled_date(schedule.day_of_month, date(today.year + (today.month == 12), today.month % 12 + 1, 1))
            return
        with SessionLocal() as db:
            actor = db.get(nc_user, schedule.updated_by)
            if not actor or actor.deleted or actor.status != 1 or actor.accessLevel != security.PAYROLL_ADMIN_ACCESS_LEVEL:
                schedule.enabled = False
                schedule.last_result = {"status": "disabled", "reason": "Scheduling administrator is inactive"}
                return
            employees = [row[0] for row in db.query(nc_EmployeeDetails.user_id).filter_by(deleted=False, is_demo=False).all()]
            if employees:
                # The generation request supports a maximum of 1000 employees at a time.
                result = {"generated_payslip_count": 0, "skipped_employees": [], "failed_employees": []}
                for start in range(0, len(employees), 1000):
                    batch = generate_for_period(db, actor=actor, pay_period=period, employee_user_ids=employees[start:start + 1000])
                    result["generated_payslip_count"] += batch["generated_payslip_count"]
                    result["skipped_employees"].extend(batch["skipped_employees"])
                    result["failed_employees"].extend(batch["failed_employees"])
            else:
                result = {"generated_payslip_count": 0, "skipped_employees": [], "failed_employees": []}
        schedule.last_result = result
        schedule.last_period = period
        following = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        schedule.next_date = next_scheduled_date(schedule.day_of_month, following)


async def run_scheduler(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(generate_due)
        except Exception:
            logger.exception("Scheduled payroll generation failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass
