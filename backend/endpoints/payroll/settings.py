from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert

import security
from database import get_db
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.settings import PayrollMonthlyInput, PayrollSchedule
from services.payroll.access import require_active_payroll_admin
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
    kind: Literal["earning", "deduction", "reimbursement", "display"]
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    value: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_value(self):
        if self.kind == "display":
            if self.amount is not None or not self.value or not self.value.strip():
                raise ValueError("Display items require a value and no amount")
        elif self.amount is None or self.value is not None:
            raise ValueError("Monetary items require an amount and no display value")
        return self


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
    return {"items": row.items if row else []}


@router.put("/employees/{employee_id}/monthly-inputs/{pay_period}")
def save_monthly_inputs(employee_id: UUID, pay_period: str, body: MonthlyInput, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    actor = require_active_payroll_admin(current_user, db)
    validate_employee_period(db, employee_id, pay_period)
    items = [item.model_dump(mode="json") for item in body.items]
    statement = insert(PayrollMonthlyInput).values(employee_id=employee_id, pay_period=pay_period, items=items, updated_by=actor.user_id)
    db.execute(statement.on_conflict_do_update(index_elements=["employee_id", "pay_period"], set_={"items": items, "updated_by": actor.user_id}))
    db.commit()
    return {"items": items}
