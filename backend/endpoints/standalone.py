from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import security
from database import get_db
from models.employeeDetails import nc_EmployeeDetails
from models.user import nc_user
from services.google_signin import google_email
from services.password_auth import check_login_source, lock_email_attempt, verify_password
from starlette.concurrency import run_in_threadpool
from services.payroll.audit import record_payroll_event
from services.nucleus import NucleusError, fetch_employee_directory
from services.private_identifiers import FIELDS, normalize, read_identifiers, set_identifier
from models.payroll.nucleus_sync import PayslipNucleusSync


router = APIRouter()
Database = Annotated[Session, Depends(get_db)]
Staff = Annotated[dict, Depends(security.get_current_user)]


class GoogleLogin(BaseModel):
    id_token: str = Field(min_length=20, max_length=8192)


def staff_login_response(db, response, user, method):
    token = security.issue_staff_token(user.user_id)
    record_payroll_event(db, actor_user_id=user.user_id, action="staff_signed_in",
                         details={"method": method})
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token, "token_type": "bearer",
            "user_id": str(user.user_id), "display_name": " ".join((user.firstName, user.lastName)).strip()}


class PasswordLogin(BaseModel):
    member_email: str = Field(min_length=3, max_length=254)
    member_password: SecretStr = Field(min_length=1, max_length=1024)


def password_login(body, db, response, source):
    check_login_source(db, source)
    email = body.member_email.strip().lower()
    bucket = lock_email_attempt(db, email)
    user = db.scalar(select(nc_user).where(func.lower(nc_user.emailID) == email,
                                           nc_user.accessLevel.in_(security.STAFF_ROLES)))
    matches = verify_password(body.member_password.get_secret_value(), user.password_hash if user else None)
    if not matches or not user or user.deleted or user.status != 1:
        bucket.attempts += 1
        db.commit()
        raise HTTPException(401, "Invalid email or password")
    db.delete(bucket)
    return staff_login_response(db, response, user, "password")


@router.post("/userlogin", tags=["Staff authentication"])
async def staff_password_login(request: Request, db: Database, response: Response):
    try:
        body = PasswordLogin.model_validate(await request.json())
    except ValueError:
        raise HTTPException(401, "Invalid email or password") from None
    return await run_in_threadpool(password_login, body, db, response,
                                   request.client.host if request.client else "unknown")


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
    return staff_login_response(db, response, user, "google")


class EmployeeProfileInput(BaseModel):
    designation: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=100)
    work_location: str | None = Field(default=None, max_length=100)
    bank_name: str | None = Field(default=None, max_length=100)
    account_number: str | None = None
    pan_number: str | None = None
    uan_number: str | None = None


PROFILE_FIELDS = ("designation", "department", "work_location", "bank_name")


def _employee_item(employee: nc_EmployeeDetails) -> dict:
    return {
        "employee_id": employee.user_id, "employee_code": employee.employee_code,
        "full_name": employee.full_name, "work_email": employee.work_email, "designation": employee.designation,
        "department": employee.department, "work_location": employee.work_location,
        "active": not employee.deleted,
    }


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


@router.post("/employees/sync", tags=["Payroll employees"])
def sync_employees(db: Database, staff: Staff):
    actor = security.require_roles(staff, db, (security.PAYROLL_ADMIN_ACCESS_LEVEL,))
    try:
        entries = fetch_employee_directory()
    except NucleusError as exc:
        raise HTTPException(503, str(exc)) from exc
    existing = {employee.employee_code: employee for employee in db.scalars(
        select(nc_EmployeeDetails).with_for_update()
    )}
    added = updated = 0
    for entry in entries:
        code = entry["employee_code"]
        employee = existing.get(code)
        if not entry["is_active"]:
            if employee and not employee.deleted:
                employee.deleted = True
                updated += 1
                record_payroll_event(db, actor_user_id=actor.user_id, action="employee_deactivated",
                                     employee_user_id=employee.user_id, details={"employee_code": code})
            continue
        first, _, last = entry["employee_name"].strip().partition(" ")
        if not first or len(first) > 100 or len(last) > 100:
            raise HTTPException(422, "Nucleus employee name is missing or too long")
        created = employee is None
        if created:
            profile_id = uuid4()
            employee = nc_EmployeeDetails(job_code=profile_id, user_id=profile_id, employee_code=code)
            db.add(employee)
            existing[code] = employee
        changes = []
        fields = {"first_name": first, "last_name": last, "work_email": entry.get("work_email"), "deleted": False}
        fields.update({field: entry[field] for field in PROFILE_FIELDS if entry.get(field) is not None})
        for field, value in fields.items():
            if getattr(employee, field) != value:
                setattr(employee, field, value)
                changes.append(field)
        saved = read_identifiers(employee)
        for field in FIELDS:
            value = normalize(field, entry.get(field))
            if value and value != saved[field]:
                set_identifier(employee, field, value)
                changes.append(field)
        if created or changes:
            record_payroll_event(db, actor_user_id=actor.user_id,
                                 action="employee_directory_linked" if created else "employee_directory_updated",
                                 employee_user_id=employee.user_id, details={"employee_code": code, "changed_fields": changes})
            added += int(created)
            updated += int(not created)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Concurrent employee sync; retry") from exc
    return {"added": added, "updated": updated, "total": len(entries)}


def _profile(db, employee_id):
    employee = db.scalar(select(nc_EmployeeDetails).where(
        nc_EmployeeDetails.user_id == employee_id, nc_EmployeeDetails.deleted.is_(False)))
    if employee is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    return employee


def _profile_response(employee):
    return {**_employee_item(employee), **{field: getattr(employee, field) for field in PROFILE_FIELDS}, **read_identifiers(employee)}


@router.get("/employees/{employee_id}", tags=["Payroll employees"])
def employee_profile(employee_id: UUID, db: Database, staff: Staff, response: Response):
    actor = security.require_roles(staff, db, (security.PAYROLL_ADMIN_ACCESS_LEVEL,))
    employee = _profile(db, employee_id)
    result = _profile_response(employee)
    record_payroll_event(db, actor_user_id=actor.user_id, action="employee_profile_viewed",
                         employee_user_id=employee.user_id, details={})
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put("/employees/{employee_id}", tags=["Payroll employees"])
async def update_employee_profile(employee_id: UUID, request: Request, db: Database, staff: Staff, response: Response):
    actor = security.require_roles(staff, db, (security.PAYROLL_ADMIN_ACCESS_LEVEL,))
    employee = _profile(db, employee_id)
    try:
        body = EmployeeProfileInput.model_validate(await request.json())
    except ValueError:
        raise HTTPException(422, "Invalid employee profile") from None
    changed = []
    saved = read_identifiers(employee)
    for field in body.model_fields_set:
        value = getattr(body, field)
        if field in FIELDS:
            if value is not None and normalize(field, value) is None:
                raise HTTPException(422, f"Invalid {field.replace('_', ' ')}")
            value = normalize(field, value)
            if saved[field] != value:
                set_identifier(employee, field, value)
                changed.append(field)
        elif getattr(employee, field) != value:
            setattr(employee, field, value)
            changed.append(field)
    if changed:
        record_payroll_event(db, actor_user_id=actor.user_id, action="employee_profile_updated",
                             employee_user_id=employee.user_id, details={"changed_fields": changed})
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return _profile_response(employee)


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
