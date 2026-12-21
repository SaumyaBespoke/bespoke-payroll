"""Payroll Admin annual income-tax policy and computation endpoints."""

from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

import security
from database import get_db
from models.employeeDetails import nc_EmployeeDetails
from models.compensationDetails import nc_CompensationDetails
from models.payroll.tax import nc_annual_tax_computation, nc_employee_tax_profile, nc_tax_policy_version
from schemas.payroll.tax import (
    ActivateTaxPolicyRequest, CalculateAnnualTaxRequest, CreateTaxPolicyRequest,
    SaveEmployeeTaxProfileRequest, TaxComputationActionRequest, TaxComputationItem,
    TaxComputationListResponse, TaxComputationResponse,
)
from services.payroll.audit import record_payroll_event
from services.payroll.tax_statement_pdf import delete_generated_tax_statement, generate_tax_statement_pdf, serve_tax_statement, preview_tax_statement_pdf
from services.payroll.storage.coordination import protect_document_write
from services.payroll.pdf_storage import private_pdf_response
from services.payroll.storage import PayslipDocumentStorageError
from services.payroll.tax_workflow import (
    active_tax_policy,
    create_policy_activation_drafts,
    create_salary_only_tax_draft,
)
from services.payroll.access import require_active_payroll_admin


router = APIRouter()


@router.get("/getTaxOverview")
def get_tax_overview(tax_year: str = Query(..., pattern=r"^\d{4}-\d{2}$"), current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    require_active_payroll_admin(current_user, db)
    year = int(tax_year[:4])
    if not 1 <= year < 9999 or tax_year[-2:] != str(year + 1)[-2:].zfill(2):
        raise HTTPException(422, "Enter a valid financial year")
    policies = db.query(nc_tax_policy_version).filter_by(country_code="IN", jurisdiction_code="national", tax_year=tax_year).order_by(nc_tax_policy_version.created_at.desc()).all()
    active = {policy.tax_regime: policy.tax_policy_code for policy in policies if policy.lifecycle_status == "active"}
    employees = db.query(nc_EmployeeDetails).order_by(nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name).all()
    profiles = {profile.employee_user_id: profile for profile in db.query(nc_employee_tax_profile).filter_by(tax_year=tax_year).all()}
    salary_ids = {job_code for (job_code,) in db.query(nc_CompensationDetails.job_code).filter(
        nc_CompensationDetails.deleted.is_(False), nc_CompensationDetails.effective_from <= date(year + 1, 3, 31),
        or_(nc_CompensationDetails.effective_to.is_(None), nc_CompensationDetails.effective_to >= date(year, 4, 1)),
    ).distinct().all()}
    latest = {}
    for item in db.query(nc_annual_tax_computation).filter_by(tax_year=tax_year).order_by(nc_annual_tax_computation.version.desc()).all():
        latest.setdefault(item.employee_user_id, item)
    rows = []
    for employee in employees:
        profile = profiles.get(employee.user_id)
        item = latest.get(employee.user_id)
        if employee.deleted:
            if not item:
                continue
            readiness = "inactive"
        elif not profile or profile.lifecycle_status != "approved":
            readiness = "profile_required"
        elif not profile.tax_applicable:
            readiness = "exempt"
        elif profile.tax_regime not in active:
            readiness = "policy_required"
        elif employee.job_code not in salary_ids:
            readiness = "salary_required"
        elif not item or item.tax_policy_code != active[profile.tax_regime] or (item.calculation_snapshot or {}).get("tax_applicability_revision", 0) != profile.tax_applicability_revision:
            readiness = "ready_to_calculate"
        else:
            readiness = item.lifecycle_status
        rows.append({
            "employee": {"employee_id": str(employee.user_id), "employee_code": employee.employee_code, "full_name": employee.full_name, "designation": employee.designation, "department": employee.department, "work_location": employee.work_location, "active": not employee.deleted},
            "regime": profile.tax_regime if profile else None, "readiness": readiness,
            "computation": _item(item) if item else None,
        })
    return {
        "employees": rows,
        "policies": [
            {
                "tax_policy_code": str(policy.tax_policy_code),
                "tax_regime": policy.tax_regime,
                "version": policy.version,
                "effective_from": policy.effective_from,
                "effective_to": policy.effective_to,
                "created_at": policy.created_at,
                "approved_at": policy.approved_at,
                "lifecycle_status": policy.lifecycle_status,
                "rules": policy.rules,
            }
            for policy in policies
        ],
    }


def _item(item: nc_annual_tax_computation) -> TaxComputationItem:
    return TaxComputationItem(
        tax_computation_code=str(item.tax_computation_code), employee_user_id=str(item.employee_user_id),
        tax_year=item.tax_year, version=item.version, projected_annual_income=item.projected_annual_income,
        taxable_income=item.taxable_income, projected_annual_tax=item.projected_annual_tax,
        tds_deducted_ytd=item.tds_deducted_ytd, remaining_tds=item.remaining_tds,
        recommended_monthly_tds=item.recommended_monthly_tds, lifecycle_status=item.lifecycle_status,
        created_at=item.created_at, published_at=item.published_at,
    )


def _employee(db: Session, employee_user_id: UUID) -> nc_EmployeeDetails:
    employee = db.query(nc_EmployeeDetails).filter(
        nc_EmployeeDetails.user_id == employee_user_id,
        or_(nc_EmployeeDetails.deleted.is_(False), nc_EmployeeDetails.deleted.is_(None)),
    ).first()
    if not employee:
        raise HTTPException(status_code=404, detail="Active employee details not found")
    return employee


@router.post("/createTaxPolicy", status_code=status.HTTP_201_CREATED)
def create_tax_policy(
    request: CreateTaxPolicyRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)
):
    """Save a draft annual tax policy; values require later approval to be used."""
    admin = require_active_payroll_admin(current_user, db)
    policy = nc_tax_policy_version(
        country_code="IN", jurisdiction_code="national", tax_year=request.tax_year, tax_regime=request.tax_regime, version=request.version,
        effective_from=request.effective_from, effective_to=request.effective_to,
        rules=request.rules.model_dump(mode="json"), lifecycle_status="draft", created_by=admin.user_id,
    )
    try:
        db.add(policy)
        db.flush()
        record_payroll_event(db, actor_user_id=admin.user_id, action="tax_policy_created", details={"tax_year": request.tax_year, "tax_regime": request.tax_regime, "version": request.version})
        db.commit()
        db.refresh(policy)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A tax policy already exists for that year and version")
    except SQLAlchemyError:
        db.rollback()
        raise
    return {"status": "success", "message": "Tax policy saved as draft", "tax_policy_code": str(policy.tax_policy_code)}


@router.post("/activateTaxPolicy")
def activate_tax_policy(
    request: ActivateTaxPolicyRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)
):
    """Approve a draft policy, optionally replacing the active version atomically."""
    admin = require_active_payroll_admin(current_user, db)
    policy = db.query(nc_tax_policy_version).filter(nc_tax_policy_version.tax_policy_code == request.tax_policy_code).with_for_update().first()
    if not policy:
        raise HTTPException(status_code=404, detail="Tax policy not found")
    if policy.lifecycle_status != "draft":
        raise HTTPException(status_code=409, detail="Only draft tax policies can be activated")
    active = db.query(nc_tax_policy_version).filter(
        nc_tax_policy_version.country_code == policy.country_code,
        nc_tax_policy_version.jurisdiction_code == policy.jurisdiction_code,
        nc_tax_policy_version.tax_year == policy.tax_year,
        nc_tax_policy_version.tax_regime == policy.tax_regime,
        nc_tax_policy_version.lifecycle_status == "active",
    ).with_for_update().first()
    if active and not request.replace_active_policy:
        raise HTTPException(
            status_code=409,
            detail="An active policy already exists for this tax year and regime; set replace_active_policy to true to retire it and activate this draft",
        )
    replaced_policy_code = None
    if active:
        active.lifecycle_status = "retired"
        replaced_policy_code = str(active.tax_policy_code)
    policy.lifecycle_status = "active"
    policy.approved_by = admin.user_id
    policy.approved_at = datetime.now(timezone.utc)
    try:
        created_drafts, skipped_drafts = create_policy_activation_drafts(
            db, policy=policy, actor_user_id=admin.user_id
        )
        if active:
            record_payroll_event(
                db,
                actor_user_id=admin.user_id,
                action="tax_policy_retired",
                details={
                    "tax_year": active.tax_year,
                    "tax_policy_code": str(active.tax_policy_code),
                    "replacement_tax_policy_code": str(policy.tax_policy_code),
                },
            )
        record_payroll_event(
            db,
            actor_user_id=admin.user_id,
            action="tax_policy_activated",
            details={
                "tax_year": policy.tax_year,
                "tax_policy_code": str(policy.tax_policy_code),
                "replaced_tax_policy_code": replaced_policy_code,
                "automatic_draft_count": created_drafts,
                "skipped_employee_count": skipped_drafts,
            },
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return {
        "status": "success",
        "message": "Tax policy replaced and activated; new annual tax drafts were created where salary data is complete" if active else "Tax policy activated; initial annual tax drafts were created where salary data is complete",
        "tax_policy_code": str(policy.tax_policy_code),
        "replaced_tax_policy_code": replaced_policy_code,
        "automatic_draft_count": created_drafts,
        "skipped_employee_count": skipped_drafts,
    }


@router.get("/getEmployeeTaxProfile")
def get_employee_tax_profile(
    employee_id: UUID, tax_year: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
):
    require_active_payroll_admin(current_user, db)
    _employee(db, employee_id)
    profile = db.query(nc_employee_tax_profile).filter(
        nc_employee_tax_profile.employee_user_id == employee_id,
        nc_employee_tax_profile.tax_year == tax_year,
    ).first()
    if profile is None:
        return {"profile": None}
    return {"profile": {
        "tax_year": profile.tax_year, "tax_regime": profile.tax_regime,
        "tax_applicable": profile.tax_applicable, "exemption_reason": profile.exemption_reason,
        "employment_start_date": profile.employment_start_date,
        "employment_end_date": profile.employment_end_date,
    }}


@router.post("/saveEmployeeTaxProfile")
def save_employee_tax_profile(
    request: SaveEmployeeTaxProfileRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)
):
    """Save employment dates and create a salary-only annual tax draft."""
    admin = require_active_payroll_admin(current_user, db)
    _employee(db, request.employee_user_id)
    profile = db.query(nc_employee_tax_profile).filter(
        nc_employee_tax_profile.employee_user_id == request.employee_user_id,
        nc_employee_tax_profile.tax_year == request.tax_year,
    ).with_for_update().first()
    if profile is None:
        profile = nc_employee_tax_profile(
            employee_user_id=request.employee_user_id, tax_year=request.tax_year, tax_regime=request.tax_regime,
            tax_applicable=request.tax_applicable if request.tax_applicable is not None else True,
            exemption_reason=(request.exemption_reason or "").strip() or None if request.tax_applicable is False else None,
            residency_status="resident", employment_start_date=request.employment_start_date,
            employment_end_date=request.employment_end_date, other_income=0,
            previous_employer_taxable_income=0, previous_employer_tds=0, declarations={},
            approved_declarations={}, lifecycle_status="approved", approved_by=admin.user_id,
            approved_at=datetime.now(timezone.utc), created_by=admin.user_id,
        )
        db.add(profile)
    else:
        # This V1 calculation is intentionally salary-only.  Clear values
        # left by earlier experimental versions so they cannot be mistaken for
        # supported inputs.
        profile.tax_regime = request.tax_regime
        if request.tax_applicable is not None and profile.tax_applicable != request.tax_applicable:
            profile.tax_applicability_revision += 1
            profile.tax_applicable = request.tax_applicable
        if profile.tax_applicable:
            profile.exemption_reason = None
        elif "exemption_reason" in request.model_fields_set:
            profile.exemption_reason = (request.exemption_reason or "").strip() or None
        profile.residency_status = "resident"
        profile.other_income = 0
        profile.previous_employer_taxable_income = 0
        profile.previous_employer_tds = 0
        profile.declarations = {}
        profile.approved_declarations = {}
        profile.employment_start_date = request.employment_start_date
        profile.employment_end_date = request.employment_end_date
        profile.lifecycle_status = "approved"
        profile.approved_by = admin.user_id
        profile.approved_at = datetime.now(timezone.utc)
        profile.updated_by = admin.user_id
        profile.updated_at = datetime.now(timezone.utc)
    try:
        db.flush()
        record_payroll_event(db, actor_user_id=admin.user_id, action="employee_tax_profile_saved", employee_user_id=request.employee_user_id, details={"tax_year": request.tax_year, "tax_regime": request.tax_regime, "tax_applicable": profile.tax_applicable, "exemption_reason": profile.exemption_reason})
        employee = _employee(db, request.employee_user_id)
        draft = create_salary_only_tax_draft(
            db,
            employee=employee,
            tax_year=request.tax_year,
            as_of_period=(request.employment_start_date.strftime("%Y-%m") if request.employment_start_date else f"{request.tax_year[:4]}-04"),
            actor_user_id=admin.user_id,
            trigger="employment_dates_updated",
        )
        db.commit()
        db.refresh(profile)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent profile update; please retry")
    except SQLAlchemyError:
        db.rollback()
        raise
    if not profile.tax_applicable:
        message = "Tax exemption saved; annual tax calculation is not required"
    elif draft:
        message = "Employee tax profile saved; annual tax calculation ready"
    else:
        message = "Employee tax profile saved; annual tax draft will be created after salary setup and an active tax policy are available"
    return {"status": "success", "message": message, "tax_profile_code": str(profile.tax_profile_code), "tax_computation_code": str(draft.tax_computation_code) if draft else None}


@router.post("/calculateAnnualTax", response_model=TaxComputationResponse, status_code=status.HTTP_201_CREATED)
def calculate_annual_tax(
    request: CalculateAnnualTaxRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)
):
    """Build a new draft using final past payslips and future effective salary versions."""
    admin = require_active_payroll_admin(current_user, db)
    employee = _employee(db, request.employee_user_id)
    profile = db.query(nc_employee_tax_profile).filter(
        nc_employee_tax_profile.employee_user_id == request.employee_user_id,
        nc_employee_tax_profile.tax_year == request.tax_year, nc_employee_tax_profile.lifecycle_status == "approved",
    ).first()
    if not profile:
        raise HTTPException(status_code=409, detail="An approved employee tax profile is required before calculation")
    if not profile.tax_applicable:
        raise HTTPException(409, "Employee has an approved tax exemption for this financial year")
    policy = active_tax_policy(db, request.tax_year, profile.tax_regime)
    if not policy:
        raise HTTPException(
            status_code=409,
            detail=f"An active {profile.tax_regime.title()} Regime tax policy is required before calculation",
        )
    try:
        computation = create_salary_only_tax_draft(
            db, employee=employee, tax_year=request.tax_year, as_of_period=request.as_of_period,
            actor_user_id=admin.user_id, trigger="manual",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if computation is None:
        raise HTTPException(409, "An effective salary structure is required before tax calculation")
    try:
        db.commit()
        db.refresh(computation)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent tax calculation; please retry")
    except SQLAlchemyError:
        db.rollback()
        raise
    return TaxComputationResponse(status="success", message="Annual tax calculation ready", computation=_item(computation))


def _require_current_tax_computation(db: Session, computation: nc_annual_tax_computation):
    profile = db.query(nc_employee_tax_profile).filter_by(tax_profile_code=computation.tax_profile_code).with_for_update().first()
    snapshot = computation.calculation_snapshot or {}
    if (not profile or profile.lifecycle_status != "approved" or not profile.tax_applicable
            or snapshot.get("tax_applicability_revision", 0) != profile.tax_applicability_revision
            or snapshot.get("employment_start_date") != (profile.employment_start_date.isoformat() if profile.employment_start_date else None)
            or snapshot.get("employment_end_date") != (profile.employment_end_date.isoformat() if profile.employment_end_date else None)):
        raise HTTPException(409, "Employee tax profile changed; calculate a new annual tax draft")
    policy = active_tax_policy(db, computation.tax_year, profile.tax_regime)
    latest = db.query(nc_annual_tax_computation.tax_computation_code).filter_by(employee_user_id=computation.employee_user_id, tax_year=computation.tax_year).order_by(nc_annual_tax_computation.version.desc()).first()
    if not policy or policy.tax_policy_code != computation.tax_policy_code or not latest or latest[0] != computation.tax_computation_code:
        raise HTTPException(409, "A newer tax calculation or policy is available. Select the latest calculation.")


@router.post("/reviewAnnualTax", response_model=TaxComputationResponse)
def review_annual_tax(request: TaxComputationActionRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    admin = require_active_payroll_admin(current_user, db)
    computation = db.query(nc_annual_tax_computation).filter(nc_annual_tax_computation.tax_computation_code == request.tax_computation_code).with_for_update().first()
    if not computation:
        raise HTTPException(status_code=404, detail="Annual tax computation not found")
    if computation.lifecycle_status != "draft":
        raise HTTPException(status_code=409, detail="Only draft annual tax computations can be reviewed")
    _require_current_tax_computation(db, computation)
    computation.lifecycle_status = "reviewed"
    try:
        record_payroll_event(db, actor_user_id=admin.user_id, action="annual_tax_reviewed", employee_user_id=computation.employee_user_id, details={"tax_computation_code": str(computation.tax_computation_code)})
        db.commit(); db.refresh(computation)
    except SQLAlchemyError:
        db.rollback(); raise
    return TaxComputationResponse(status="success", message="Annual tax computation reviewed", computation=_item(computation))


@router.post("/publishAnnualTax", response_model=TaxComputationResponse)
def publish_annual_tax(request: TaxComputationActionRequest, current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    admin = require_active_payroll_admin(current_user, db)
    computation = db.query(nc_annual_tax_computation).filter(nc_annual_tax_computation.tax_computation_code == request.tax_computation_code).with_for_update().first()
    if not computation:
        raise HTTPException(status_code=404, detail="Annual tax computation not found")
    if computation.lifecycle_status != "reviewed":
        raise HTTPException(status_code=409, detail="Only reviewed annual tax computations can be published")
    _require_current_tax_computation(db, computation)
    generated_path = None
    try:
        protect_document_write(db)
        computation.lifecycle_status = "published"
        computation.published_by = admin.user_id
        computation.published_at = datetime.now(timezone.utc)
        employee_user = db.get(nc_EmployeeDetails, computation.employee_user_id)
        if not employee_user:
            raise HTTPException(409, "Employee details are unavailable")
        generated_path = generate_tax_statement_pdf(computation=computation, employee_name=employee_user.full_name, employee_code=employee_user.employee_code)
        computation.statement_file_path = generated_path
        db.flush()
        record_payroll_event(db, actor_user_id=admin.user_id, action="annual_tax_published", employee_user_id=computation.employee_user_id, details={"tax_computation_code": str(computation.tax_computation_code)})
        db.commit()
    except PayslipDocumentStorageError as exc:
        db.rollback()
        delete_generated_tax_statement(generated_path)
        raise HTTPException(503, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        delete_generated_tax_statement(generated_path)
        raise
    db.refresh(computation)
    return TaxComputationResponse(status="success", message="Annual tax statement generated", computation=_item(computation))


@router.get("/getEmployeeAnnualTax", response_model=TaxComputationListResponse)
def get_employee_annual_tax(
    employee_id: UUID,
    tax_year: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    current_user: dict = Depends(security.get_current_user),
    db: Session = Depends(get_db),
):
    """Allow Finance to review the employee's annual tax calculation history."""
    require_active_payroll_admin(current_user, db)
    computations = (
        db.query(nc_annual_tax_computation)
        .filter(nc_annual_tax_computation.employee_user_id == employee_id,
                nc_annual_tax_computation.tax_year == tax_year)
        .order_by(nc_annual_tax_computation.version.desc())
        .all()
    )
    return TaxComputationListResponse(
        status="success", message="Annual tax computations fetched",
        total=len(computations), computations=[_item(item) for item in computations],
    )


@router.get("/getPublishedAnnualTaxStatements")
def get_published_annual_tax_statements(
    current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db),
    tax_year: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
    search: str | None = Query(None, max_length=150), offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
):
    require_active_payroll_admin(current_user, db)
    query = db.query(nc_annual_tax_computation, nc_EmployeeDetails).join(nc_EmployeeDetails, nc_EmployeeDetails.user_id == nc_annual_tax_computation.employee_user_id).filter(nc_annual_tax_computation.lifecycle_status == "published")
    if tax_year:
        query = query.filter(nc_annual_tax_computation.tax_year == tax_year)
    if search:
        query = query.filter(or_(nc_EmployeeDetails.employee_code.icontains(search, autoescape=True), func.concat_ws(" ", nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name).icontains(search, autoescape=True)))
    total = query.count()
    rows = query.order_by(nc_annual_tax_computation.tax_year.desc(), nc_EmployeeDetails.first_name, nc_EmployeeDetails.last_name, nc_annual_tax_computation.version.desc(), nc_annual_tax_computation.tax_computation_code).offset(offset).limit(limit).all()
    return {"total": total, "statements": [{"employee_name": employee.full_name, "employee_code": employee.employee_code, "computation": _item(computation)} for computation, employee in rows]}


@router.get("/previewAnnualTaxStatement")
def preview_annual_tax_statement(tax_computation_code: UUID = Query(...), current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    require_active_payroll_admin(current_user, db)
    computation = db.get(nc_annual_tax_computation, tax_computation_code)
    if not computation:
        raise HTTPException(404, "Annual tax calculation not found")
    filename = f"annual-tax-{computation.tax_year}.pdf"
    if computation.lifecycle_status == "published":
        return serve_tax_statement(computation.statement_file_path, filename=filename)
    employee = db.get(nc_EmployeeDetails, computation.employee_user_id)
    if not employee:
        raise HTTPException(404, "Employee not found")
    return private_pdf_response(preview_tax_statement_pdf(computation=computation, employee_name=employee.full_name), filename=filename)


@router.get("/downloadAnnualTaxStatement")
def download_annual_tax_statement(tax_computation_code: UUID = Query(...), current_user: dict = Depends(security.get_current_user), db: Session = Depends(get_db)):
    """Allow Payroll Admin to download a published employee tax statement."""
    require_active_payroll_admin(current_user, db)
    computation = db.query(nc_annual_tax_computation).filter(
        nc_annual_tax_computation.tax_computation_code == tax_computation_code,
        nc_annual_tax_computation.lifecycle_status == "published",
    ).first()
    if not computation:
        raise HTTPException(status_code=404, detail="Annual tax statement not found")
    return serve_tax_statement(computation.statement_file_path, filename=f"annual-tax-{computation.tax_year}.pdf")
