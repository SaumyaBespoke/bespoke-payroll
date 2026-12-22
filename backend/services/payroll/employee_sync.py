"""Synchronize Nucleus employee profiles and retain the last sync summary."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from models.employeeDetails import nc_EmployeeDetails
from models.payroll.settings import PayrollEmployeeSync
from services.nucleus import NucleusError, fetch_employee_directory
from services.payroll.audit import record_payroll_event
from services.private_identifiers import FIELDS, normalize, read_identifiers, set_identifier


PROFILE_FIELDS = ("designation", "department", "work_location", "bank_name")
FIELD_LENGTHS = {"designation": 255, "department": 100, "work_location": 100, "bank_name": 100, "work_email": 254}


def sync_status(row):
    return {"last_attempt_at": row.last_attempt_at, "last_successful_at": row.last_successful_at,
            "last_result": row.last_result}


def _apply_employee(db, entry, employee, actor_id):
    code = entry["employee_code"]
    if not isinstance(entry["is_active"], bool):
        raise HTTPException(422, "Invalid employee active status")
    if not entry["is_active"]:
        if employee is None or employee.deleted:
            return "unchanged", employee
        employee.deleted = True
        record_payroll_event(db, actor_user_id=actor_id, action="employee_deactivated",
                             employee_user_id=employee.user_id, details={"employee_code": code})
        return "deactivated", employee

    first, _, last = entry["employee_name"].strip().partition(" ")
    if not first or len(first) > 100 or len(last) > 100:
        raise HTTPException(422, "Employee name is missing or too long")
    fields = {"first_name": first, "last_name": last, "work_email": entry.get("work_email"), "deleted": False}
    fields.update({field: entry[field] for field in PROFILE_FIELDS if entry.get(field) is not None})
    for field, length in FIELD_LENGTHS.items():
        value = fields.get(field)
        if value is not None and (not isinstance(value, str) or len(value) > length):
            raise HTTPException(422, f"Invalid {field.replace('_', ' ')}")

    identifiers = {}
    for field in FIELDS:
        raw = entry.get(field)
        if raw is not None and raw != "":
            value = normalize(field, raw)
            if value is None:
                raise HTTPException(422, f"Invalid {field.replace('_', ' ')}")
            identifiers[field] = value

    created = employee is None
    reactivated = bool(employee and employee.deleted)
    if created:
        profile_id = uuid4()
        employee = nc_EmployeeDetails(job_code=profile_id, user_id=profile_id, employee_code=code)
        db.add(employee)
    changes = []
    for field, value in fields.items():
        if getattr(employee, field) != value:
            setattr(employee, field, value)
            changes.append(field)
    saved = read_identifiers(employee)
    for field, value in identifiers.items():
        if saved[field] != value:
            set_identifier(employee, field, value)
            changes.append(field)

    outcome = "added" if created else "reactivated" if reactivated else "updated" if changes else "unchanged"
    if outcome != "unchanged":
        action = {"added": "employee_directory_linked", "reactivated": "employee_reactivated",
                  "updated": "employee_directory_updated"}[outcome]
        record_payroll_event(db, actor_user_id=actor_id, action=action, employee_user_id=employee.user_id,
                             details={"employee_code": code, "changed_fields": changes})
    return outcome, employee


def synchronize_employees(db, actor):
    # Serialize complete directory reads and writes so older snapshots cannot
    # overwrite newer ones during concurrent manual syncs.
    status = db.get(PayrollEmployeeSync, 1, with_for_update=True)
    actor_id = actor.user_id
    status.last_attempt_at = datetime.now(timezone.utc)
    counts = {key: 0 for key in ("added", "updated", "deactivated", "reactivated", "unchanged", "failed")}
    try:
        entries = fetch_employee_directory()
    except NucleusError as exc:
        status.last_result = {**counts, "status": "failed", "total": 0, "error": str(exc), "errors": []}
        db.commit()
        raise HTTPException(503, str(exc)) from exc

    existing = {employee.employee_code: employee for employee in db.scalars(select(nc_EmployeeDetails).with_for_update())}
    errors = []
    for entry in entries:
        code = entry["employee_code"]
        try:
            # Isolate a malformed employee from the rest of the directory.
            with db.begin_nested():
                outcome, employee = _apply_employee(db, entry, existing.get(code), actor_id)
                db.flush()
        except (HTTPException, IntegrityError, AttributeError, TypeError) as exc:
            counts["failed"] += 1
            message = str(exc.detail) if isinstance(exc, HTTPException) else "Invalid or conflicting employee record"
            errors.append({"employee_code": code, "reason": message})
            continue
        existing[code] = employee
        counts[outcome] += 1

    result = {**counts, "total": len(entries), "status": "partial" if counts["failed"] else "success", "errors": errors}
    if not counts["failed"]:
        status.last_successful_at = datetime.now(timezone.utc)
    status.last_result = result
    db.commit()
    return {**result, **sync_status(status)}
