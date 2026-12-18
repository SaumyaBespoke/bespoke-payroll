from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import security
from database import get_db
from models.employeeDetails import nc_EmployeeDetails
from models.user import nc_user
from services.google_signin import google_email
from services.nucleus import NucleusError, employee_directory_page, find_active_employee
from models.payroll.nucleus_sync import PayslipNucleusSync


router = APIRouter()
Database = Annotated[Session, Depends(get_db)]
Staff = Annotated[dict, Depends(security.get_current_user)]


class GoogleLogin(BaseModel):
    id_token: str = Field(min_length=20, max_length=8192)


@router.post("/userlogin/google", tags=["Staff authentication"])
def staff_google_login(body: GoogleLogin, db: Database, response: Response):
    email = google_email(body.id_token)
    user = db.scalar(select(nc_user).where(
        func.lower(nc_user.emailID) == email,
        nc_user.accessLevel.in_(security.STAFF_ROLES),
        nc_user.status == 1,
        nc_user.deleted.is_(False),
    ))
    if user is None:
        raise HTTPException(status_code=401, detail="This Google account cannot sign in to Payroll")
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": security.issue_staff_token(user.user_id), "token_type": "bearer"}


class EmployeeInput(BaseModel):
    employee_code: str = Field(pattern=r"^[0-9]{1,50}$")
    designation: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=100)
    work_location: str | None = Field(default=None, max_length=100)
    pan_last_four: str | None = Field(default=None, pattern=r"^[A-Z0-9]{4}$")
    uan_last_four: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    bank_name: str | None = Field(default=None, max_length=100)
    account_last_four: str | None = Field(default=None, pattern=r"^[0-9]{4}$")


def _employee_item(employee: nc_EmployeeDetails) -> dict:
    return {
        "employee_id": employee.user_id, "employee_code": employee.employee_code,
        "full_name": employee.full_name, "designation": employee.designation,
        "department": employee.department, "work_location": employee.work_location,
        "active": not employee.deleted,
    }


@router.get("/employees/directory", tags=["Payroll employees"])
def directory(
    staff: Staff, db: Database, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
):
    security.require_roles(staff, db, security.STAFF_ROLES)
    try:
        return employee_directory_page(offset, limit)
    except NucleusError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/employees", tags=["Payroll employees"])
def list_employees(
    db: Database, staff: Staff,
    search: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    security.require_roles(staff, db, security.STAFF_ROLES)
    query = select(nc_EmployeeDetails)
    if search:
        query = query.where(or_(
            nc_EmployeeDetails.employee_code.icontains(search, autoescape=True),
            nc_EmployeeDetails.first_name.icontains(search, autoescape=True),
            nc_EmployeeDetails.last_name.icontains(search, autoescape=True),
        ))
    rows = db.scalars(query.order_by(nc_EmployeeDetails.employee_code).offset(offset).limit(limit))
    return {"employees": [_employee_item(employee) for employee in rows], "offset": offset, "limit": limit}


@router.post("/employees", tags=["Payroll employees"])
def save_employee(body: EmployeeInput, db: Database, staff: Staff):
    security.require_roles(staff, db, (security.PAYROLL_ADMIN_ACCESS_LEVEL,))
    employee_code = str(int(body.employee_code))
    try:
        entry = find_active_employee(employee_code)
    except NucleusError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(status_code=404, detail="Active employee code not found in Nucleus")
    first_name, _, last_name = entry["employee_name"].strip().partition(" ")
    if not first_name or len(first_name) > 100 or len(last_name) > 100:
        raise HTTPException(status_code=422, detail="Nucleus employee name is missing or too long")
    employee = db.scalar(select(nc_EmployeeDetails).where(nc_EmployeeDetails.employee_code == employee_code))
    if employee is None:
        profile_id = uuid4()
        employee = nc_EmployeeDetails(job_code=profile_id, user_id=profile_id, employee_code=employee_code)
        db.add(employee)
    employee.first_name = first_name
    employee.last_name = last_name
    employee.deleted = False
    for field in ("designation", "department", "work_location", "bank_name",
                  "account_last_four", "pan_last_four", "uan_last_four"):
        if field in body.model_fields_set:
            setattr(employee, field, getattr(body, field))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Employee code was registered concurrently; retry") from exc
    return _employee_item(employee)


@router.get("/payslips/{payslip_code}/nucleus-sync", tags=["Payslip workflow"])
def publication_status(payslip_code: UUID, db: Database, staff: Staff):
    security.require_roles(staff, db, security.STAFF_ROLES)
    row = db.get(PayslipNucleusSync, payslip_code)
    if row is None:
        raise HTTPException(status_code=404, detail="No Nucleus publication is queued for this payslip")
    return {
        "status": row.status, "attempts": row.attempts,
        "nucleus_payslip_code": row.nucleus_payslip_code, "last_error": row.last_error,
    }
