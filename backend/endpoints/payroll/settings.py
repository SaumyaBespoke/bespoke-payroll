from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert

import security
from database import get_db
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.settings import PayrollMonthlyInput, PayrollSchedule
from services.payroll.access import require_active_payroll_admin
from services.payroll.audit import record_payroll_event
from services.payroll.calculation_rules import pay_period_dates
from services.payroll.scheduling import local_today, next_scheduled_date

router = APIRouter()


class ScheduleInput(BaseModel):
    enabled: bool
    day_of_month: int = Field(ge=1, le=31)


def schedule_response(row):
    return {"enabled": row.enabled, "day_of_month": row.day_of_month, "timezone": "Asia/Kolkata",
            "next_date": row.next_date, "last_period": row.last_period, "last_result": row.last_result}


@router.get("/payroll/schedule")
def get_schedule(current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    require_active_payroll_admin(current_user, db)
    return schedule_response(db.get(PayrollSchedule, 1))


@router.put("/payroll/schedule")
def update_schedule(body: ScheduleInput, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    row = db.query(PayrollSchedule).filter_by(id=1).with_for_update().one()
    row.enabled = body.enabled
    row.day_of_month = body.day_of_month
    row.updated_by = actor.user_id
    row.next_date = next_scheduled_date(body.day_of_month, local_today()) if body.enabled else None
    db.commit()
    return schedule_response(row)


class OptionalItem(BaseModel):
    label: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")
    kind: Literal["earning", "deduction"]
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


def editable_monthly_items(items):
    # Older reimbursement items already increased pay. Show them as earnings
    # while retaining historical display-only data on saved records.
    return [
        {"label": item["label"], "kind": "earning" if item["kind"] == "reimbursement" else item["kind"],
         "amount": item["amount"]}
        for item in items if item["kind"] != "display"
    ]


class MonthlyInput(BaseModel):
    items: list[OptionalItem] = Field(max_length=100)


def validate_employee_period(db, employee_id, pay_period):
    try:
        start, _ = pay_period_dates(pay_period)
        if start.strftime("%Y-%m") != pay_period:
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "Expected pay period YYYY-MM") from None
    employee = db.query(nc_EmployeeDetails).filter_by(user_id=employee_id, deleted=False).first()
    if not employee:
        raise HTTPException(404, "Employee not found")


@router.get("/employees/{employee_id}/monthly-inputs/{pay_period}")
def get_monthly_inputs(employee_id: UUID, pay_period: str, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    require_active_payroll_admin(current_user, db)
    validate_employee_period(db, employee_id, pay_period)
    row = db.get(PayrollMonthlyInput, (employee_id, pay_period))
    return {"items": editable_monthly_items(row.items) if row else []}


@router.put("/employees/{employee_id}/monthly-inputs/{pay_period}")
def save_monthly_inputs(employee_id: UUID, pay_period: str, body: MonthlyInput, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    validate_employee_period(db, employee_id, pay_period)
    items = [item.model_dump(mode="json") for item in body.items]
    existing = db.query(PayrollMonthlyInput).filter_by(employee_id=employee_id, pay_period=pay_period).with_for_update().first()
    legacy = [item for item in existing.items if item["kind"] == "display"] if existing else []
    stored_items = items + legacy
    statement = insert(PayrollMonthlyInput).values(employee_id=employee_id, pay_period=pay_period, items=stored_items, updated_by=actor.user_id)
    db.execute(statement.on_conflict_do_update(index_elements=["employee_id", "pay_period"], set_={"items": stored_items, "updated_by": actor.user_id}))
    record_payroll_event(db, actor_user_id=actor.user_id, action="monthly_inputs_updated",
                         employee_user_id=employee_id, details={"pay_period": pay_period, "item_count": len(items)})
    db.commit()
    return {"items": items}


class PayComponent(OptionalItem):
    employee_ids: list[UUID] = Field(min_length=1, max_length=1000)


class AddComponents(BaseModel):
    components: list[PayComponent] = Field(min_length=1, max_length=20)


def validate_period(pay_period):
    try:
        if pay_period_dates(pay_period)[0].strftime("%Y-%m") != pay_period:
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "Expected pay period YYYY-MM") from None


@router.get("/payroll/monthly-inputs/{pay_period}")
def list_monthly_inputs(pay_period: str, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Saved components for everyone in one month, keyed by employee."""
    require_active_payroll_admin(current_user, db)
    validate_period(pay_period)
    rows = db.query(PayrollMonthlyInput).filter_by(pay_period=pay_period).all()
    return {"items": {str(row.employee_id): editable_monthly_items(row.items) for row in rows}}


@router.post("/payroll/monthly-inputs/{pay_period}")
def add_monthly_components(pay_period: str, body: AddComponents, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Add components to many employees at once. Everything is saved, or nothing is."""
    actor = require_active_payroll_admin(current_user, db)
    validate_period(pay_period)
    added = {}
    for component in body.components:
        item = component.model_dump(mode="json", exclude={"employee_ids"})
        for employee_id in set(component.employee_ids):
            added.setdefault(employee_id, []).append(item)
    # A fixed order keeps two administrators saving together from deadlocking.
    employee_ids = sorted(added)
    known = {row[0] for row in db.query(nc_EmployeeDetails.user_id).filter(
        nc_EmployeeDetails.user_id.in_(employee_ids), nc_EmployeeDetails.deleted.is_(False)).all()}
    if len(known) != len(employee_ids):
        raise HTTPException(404, "An employee was not found; nothing was saved")
    for employee_id in employee_ids:
        db.execute(insert(PayrollMonthlyInput).values(
            employee_id=employee_id, pay_period=pay_period, items=[], updated_by=actor.user_id,
        ).on_conflict_do_nothing(index_elements=["employee_id", "pay_period"]))
        row = db.query(PayrollMonthlyInput).filter_by(
            employee_id=employee_id, pay_period=pay_period).with_for_update().populate_existing().one()
        items = [*row.items, *added[employee_id]]
        if len(items) > 100:
            raise HTTPException(422, "An employee can have at most 100 components in a month; nothing was saved")
        row.items = items
        row.updated_by = actor.user_id
        record_payroll_event(db, actor_user_id=actor.user_id, action="monthly_inputs_updated",
                             employee_user_id=employee_id, details={"pay_period": pay_period, "item_count": len(items)})
    db.commit()
    return {"employee_count": len(employee_ids)}
