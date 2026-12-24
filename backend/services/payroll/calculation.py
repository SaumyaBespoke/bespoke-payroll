"""Create draft payslips from effective employee compensation."""

from uuid import uuid4
import logging
from contextlib import closing
from datetime import datetime, timezone
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from time import perf_counter
import os

from fastapi import HTTPException
from sqlalchemy import or_, select

from models.compensationDetails import nc_CompensationDetails
from models.employeeDetails import nc_EmployeeDetails
from models.payroll.runs import nc_payroll_run
from models.payroll.settings import PayrollMonthlyInput
from models.payroll.payslips import nc_payslip
from models.payroll.payslip_lines import nc_payslip_line
from models.payroll.tax import nc_annual_tax_computation, nc_employee_tax_profile, nc_tax_policy_version
from services.payroll.calculation_rules import (
    calculate_basic_salary,
    earnings_proration_factor,
    pay_period_dates,
    payable_days_for_period,
)
from services.payroll.audit import record_payroll_event
from services.payroll.tds import tds_line_filter
from services.payroll.payslip_documents import (
    assign_stored_payslip_document,
    generate_and_store_payslip_pdf,
    delete_stored_payslip_document,
)
from services.payroll.storage.types import PayslipDocumentStorageError
from services.payroll.storage.coordination import protect_generation
from services.payroll.document_pipeline import completed_document_jobs
from services.payroll.timing import elapsed_ms, log_timing
from services.payroll.tax_calculation import tax_year_for_period, tax_year_months


logger = logging.getLogger(__name__)

NO_LOP_DAYS = Decimal("0")


@dataclass(frozen=True)
class PayrollCalculationResult:
    generated_payslip_count: int
    skipped_employees: list[dict[str, str]]
    failed_employees: list[dict[str, str]]


def _published_tax_tds_by_employee(db, *, employee_profiles, pay_period: str) -> tuple[dict, set, set]:
    """Resolve approved monthly TDS when an annual tax policy is active.

    An active policy opts the financial year into the annual-tax workflow.
    Payroll cannot silently revert to a manually entered compensation TDS for
    an employee who has no published computation in that situation.
    """
    employee_ids = list(employee_profiles)
    if not employee_ids:
        return {}, set(), set()
    tax_year = tax_year_for_period(pay_period)
    active_policies = db.query(nc_tax_policy_version.tax_policy_code, nc_tax_policy_version.tax_regime).filter(
        nc_tax_policy_version.country_code == "IN",
        nc_tax_policy_version.jurisdiction_code == "national",
        nc_tax_policy_version.tax_year == tax_year,
        nc_tax_policy_version.lifecycle_status == "active",
    ).all()
    if not active_policies:
        return {}, set(employee_ids), set()
    active_policy_codes = dict(active_policies)
    computations = db.query(nc_annual_tax_computation).filter(
        nc_annual_tax_computation.employee_user_id.in_(employee_ids),
        nc_annual_tax_computation.tax_year == tax_year,
        nc_annual_tax_computation.lifecycle_status == "published",
        nc_annual_tax_computation.tax_policy_code.in_(list(active_policy_codes)),
    ).order_by(nc_annual_tax_computation.version.desc()).all()
    selected = {}
    historical_candidates = {}
    historical_checked = set()
    for computation in computations:
        profile = employee_profiles[computation.employee_user_id]
        if active_policy_codes[computation.tax_policy_code] != profile.tax_regime:
            continue
        if (computation.calculation_snapshot or {}).get("tax_applicability_revision", 0) != profile.tax_applicability_revision:
            continue
        snapshot = computation.calculation_snapshot or {}
        start_period = snapshot.get("tds_application_start_period")
        if start_period and start_period <= pay_period:
            selected.setdefault(computation.employee_user_id, computation)
        elif computation.employee_user_id not in historical_checked and start_period and Decimal(str((snapshot.get("monthly_earnings") or {}).get(pay_period, 0))) > 0:
            # Existing published statements may start in a later month while
            # already including a salary forecast for this missing period.
            historical_candidates.setdefault(computation.employee_user_id, computation)
        historical_checked.add(computation.employee_user_id)
    if historical_candidates:
        published_target_ids = set(db.scalars(select(nc_payslip.job_code).where(
            nc_payslip.job_code.in_(historical_candidates),
            nc_payslip.pay_period == pay_period,
            nc_payslip.lifecycle_status == "published",
        )))
        for employee_id, computation in historical_candidates.items():
            if employee_id not in published_target_ids:
                selected.setdefault(employee_id, computation)
    missing = set(employee_ids) - set(selected)
    periods = tax_year_months(tax_year)
    # Backfilled and corrected months must also credit TDS already paid in later months.
    other_periods = [period for period in periods if period != pay_period]
    historical_payslips = db.query(nc_payslip).filter(
        nc_payslip.job_code.in_(employee_ids),
        nc_payslip.pay_period.in_(other_periods),
        nc_payslip.lifecycle_status == "published",
    ).order_by(nc_payslip.job_code, nc_payslip.pay_period, nc_payslip.version.desc()).all()
    latest_payslip_by_employee_period = {}
    for payslip in historical_payslips:
        latest_payslip_by_employee_period.setdefault((payslip.job_code, payslip.pay_period), payslip)
    latest_payslip_codes = [payslip.payslip_code for payslip in latest_payslip_by_employee_period.values()]
    paid_tds_by_payslip = {
        payslip_code: Decimal(str(amount or 0))
        for payslip_code, amount in db.query(nc_payslip_line.payslip_code, nc_payslip_line.amount).filter(
            nc_payslip_line.payslip_code.in_(latest_payslip_codes),
            tds_line_filter(nc_payslip_line.line_key),
        ).all()
    } if latest_payslip_codes else {}
    paid_tds_by_employee = {}
    for (employee_id, _), payslip in latest_payslip_by_employee_period.items():
        paid_tds_by_employee[employee_id] = paid_tds_by_employee.get(employee_id, Decimal("0")) + paid_tds_by_payslip.get(payslip.payslip_code, Decimal("0"))

    calculated = {}
    for employee_id, computation in selected.items():
        snapshot = computation.calculation_snapshot or {}
        application_start = min(snapshot.get("tds_application_start_period") or pay_period, pay_period)
        salary_months = snapshot.get("monthly_earnings") or {}
        remaining_months = [
            period for period in periods
            if period >= pay_period
            and period >= application_start
            and (employee_id, period) not in latest_payslip_by_employee_period
            and Decimal(str(salary_months.get(period, 0))) > 0
        ]
        if not remaining_months:
            calculated[employee_id] = Decimal("0")
            continue
        # Always use the exact remaining annual liability. This makes the
        # final payroll month absorb any one-paise rounding difference rather
        # than over- or under-deducting tax across the financial year.
        exact_remaining = max(
            Decimal("0"),
            Decimal(str(computation.projected_annual_tax)) - paid_tds_by_employee.get(employee_id, Decimal("0")),
        )
        calculated[employee_id] = (exact_remaining / len(remaining_months)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    return calculated, missing, set(active_policy_codes.values())


def eligible_payroll_employee_query(db):
    """Return active payroll profiles."""
    return db.query(nc_EmployeeDetails).filter(nc_EmployeeDetails.deleted.is_(False))


def _snapshot_amount(value: Decimal) -> str:
    return f"{value:.2f}"


def _build_snapshot(
    *,
    payroll_run: nc_payroll_run,
    employee: nc_EmployeeDetails,
    period_start,
    period_end,
    payment_date,
    paid_days: Decimal,
    earnings: list[dict],
    deductions: list[dict],
    employer_contributions: list[dict],
    gross_earnings: Decimal,
    total_deductions: Decimal,
    net_pay: Decimal,
) -> dict:
    account_number = employee.account_last_four
    masked_account = f"XXXX-{account_number[-4:]}" if account_number else "N/A"
    return {
        "is_demo": employee.is_demo,
        "employer": {
            "name": os.getenv("PAYROLL_EMPLOYER_NAME", "Bespoke Technology Co"),
            "address_lines": [
                line.strip()
                for line in os.getenv("PAYROLL_EMPLOYER_ADDRESS", "Bengaluru, Karnataka|India").split("|")
                if line.strip()
            ],
        },
        "employee": {
            "full_name": employee.full_name,
            "employee_code": str(employee.employee_code),
            "department": employee.department or "N/A",
            "designation": employee.designation or "N/A",
            "location": employee.work_location or os.getenv("PAYROLL_DEFAULT_LOCATION", "N/A"),
            "pan": f"XXXXXX{employee.pan_last_four}" if employee.pan_last_four else "N/A",
            "uan": f"XXXXXXXX{employee.uan_last_four}" if employee.uan_last_four else "N/A",
            "bank_name": employee.bank_name or "N/A",
            "bank_account_masked": masked_account,
        },
        "period": {
            "label": payroll_run.pay_period,
            "start_date": period_start.isoformat(),
            "end_date": period_end.isoformat(),
            "paid_days": str(paid_days),
            "lop_days": str(NO_LOP_DAYS),
            "payment_date": payment_date.isoformat(),
        },
        "earnings": [{"label": row["label"], "amount": _snapshot_amount(row["amount"])} for row in earnings],
        "deductions": [{"label": row["label"], "amount": _snapshot_amount(row["amount"])} for row in deductions],
        "employer_contributions": [
            {"label": row["label"], "amount": _snapshot_amount(row["amount"])}
            for row in employer_contributions
        ],
        "totals": {
            "gross_earnings": _snapshot_amount(gross_earnings),
            "total_deductions": _snapshot_amount(total_deductions),
            "net_pay": _snapshot_amount(net_pay),
        },
        "meta": {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")},
    }


def resolve_payroll_readiness(db, *, employees, pay_period: str, replacement=None):
    """Resolve the exact profile, salary, tax and duplicate checks used for drafts."""
    period_start, period_end = pay_period_dates(pay_period)
    skipped_employees = []
    existing_employee_ids = {
        employee_id
        for (employee_id,) in db.query(nc_payslip.job_code).filter(
            nc_payslip.job_code.in_([employee.user_id for employee in employees]),
            nc_payslip.pay_period == pay_period,
        ).all()
    } if employees else set()
    candidates = []
    for employee in employees:
        if employee.user_id in existing_employee_ids and (replacement is None or employee.user_id != replacement.job_code):
            skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "already_generated", "reason": "A payslip already exists for this pay period"})
        else:
            candidates.append(employee)

    if not candidates:
        return [], skipped_employees, {}, {}

    candidate_ids = [employee.user_id for employee in candidates]
    tax_year = tax_year_for_period(pay_period)
    tax_profiles = {
        profile.employee_user_id: profile
        for profile in db.query(nc_employee_tax_profile).filter(
            nc_employee_tax_profile.employee_user_id.in_(candidate_ids),
            nc_employee_tax_profile.tax_year == tax_year,
            nc_employee_tax_profile.lifecycle_status == "approved",
        ).all()
    }

    job_codes = [employee.job_code for employee in candidates]
    compensation_candidates: dict = {}
    for compensation in db.query(nc_CompensationDetails).filter(
        nc_CompensationDetails.job_code.in_(job_codes),
        nc_CompensationDetails.deleted.is_(False),
        nc_CompensationDetails.effective_from <= period_end,
        or_(nc_CompensationDetails.effective_to.is_(None), nc_CompensationDetails.effective_to >= period_start),
    ).order_by(nc_CompensationDetails.effective_from.desc()).all():
        compensation_candidates.setdefault(compensation.job_code, compensation)

    tax_tds_by_employee, employees_without_published_tax, active_tax_regimes = _published_tax_tds_by_employee(
        db, employee_profiles={employee_id: profile for employee_id, profile in tax_profiles.items() if profile.tax_applicable}, pay_period=pay_period
    )
    ready_employees = []
    for employee in candidates:
        profile = tax_profiles.get(employee.user_id)
        if not profile:
            skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "tax_profile_required", "reason": "An approved employment and tax profile is required"})
            continue
        compensation = compensation_candidates.get(employee.job_code)
        if not compensation:
            skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "salary_required", "reason": "No effective salary structure exists for this pay period"})
            continue
        paid_days = payable_days_for_period(
            pay_period,
            employment_start_date=profile.employment_start_date,
            employment_end_date=profile.employment_end_date,
        )
        if paid_days == 0:
            skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "outside_employment", "reason": "Employee is not employed during this pay period"})
            continue
        if compensation.effective_from > period_start and profile.employment_start_date != compensation.effective_from:
            skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "employment_date_mismatch", "reason": "Initial salary effective date does not match employment start date"})
            continue
        if employee.user_id in employees_without_published_tax:
            if profile.tax_regime not in active_tax_regimes:
                skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "tax_policy_required", "reason": f"Activate the {profile.tax_regime.title()} Regime policy in Annual Tax"})
            else:
                skipped_employees.append({"employee_user_id": str(employee.user_id), "status": "tax_statement_required", "reason": "Review and publish an annual tax calculation that includes this pay period"})
            continue
        ready_employees.append((employee, compensation, paid_days))

    return ready_employees, skipped_employees, tax_profiles, tax_tds_by_employee


def resolve_payment_date(pay_period, payment_date=None):
    period_start, period_end = pay_period_dates(pay_period)
    payment_date = payment_date or period_end
    if not period_start <= payment_date <= period_end:
        raise HTTPException(422, "Payment date must fall inside the payroll pay period")
    return payment_date


def calculate_payroll_run(db, *, payroll_run: nc_payroll_run, payroll_admin, calculation_request, replacement=None, correction_reason=None) -> PayrollCalculationResult:
    """Create new draft payslips without mutating existing monthly records.

    Payroll setup often happens gradually.  A repeated calculation therefore
    creates drafts only for ready employees who do not already have a payslip
    for the month; it never recalculates or overwrites a prior draft, reviewed,
    rejected, or published slip.
    """
    started = perf_counter()
    pay_period = payroll_run.pay_period
    period_start, period_end = pay_period_dates(pay_period)
    payment_date = resolve_payment_date(payroll_run.pay_period, calculation_request.payment_date)

    requested_ids = set(calculation_request.employee_user_ids or [])
    eligible_employees = eligible_payroll_employee_query(db).order_by(nc_EmployeeDetails.employee_code.asc()).all()
    if not eligible_employees:
        raise HTTPException(status_code=409, detail="No active employees with employee details are available for this payroll run")

    eligible_by_id = {employee.user_id: employee for employee in eligible_employees}
    skipped_employees: list[dict[str, str]] = []
    if requested_ids:
        for employee_id in sorted(requested_ids - set(eligible_by_id), key=str):
            skipped_employees.append({"employee_user_id": str(employee_id), "reason": "Employee is not active or has no employee profile"})
        employees = [eligible_by_id[employee_id] for employee_id in requested_ids if employee_id in eligible_by_id]
    else:
        employees = eligible_employees

    ready_employees, not_ready, tax_profiles, tax_tds_by_employee = resolve_payroll_readiness(
        db, employees=employees, pay_period=payroll_run.pay_period, replacement=replacement,
    )
    skipped_employees.extend(not_ready)

    if not ready_employees:
        log_timing("monthly_generation_batch", started, period=pay_period, generated=0,
                   skipped=len(skipped_employees), status="success")
        return PayrollCalculationResult(generated_payslip_count=0, skipped_employees=skipped_employees, failed_employees=[])

    failed_employees = []
    failed_documents = []
    document_jobs = []
    generated = 0
    batch_completed = False
    preparation_ms = 0.0
    documents_ms = 0.0
    run_code = payroll_run.payroll_run_code
    actor_id = payroll_admin.user_id
    replacement_published = bool(replacement and replacement.lifecycle_status == "published")
    replacement_code = replacement.payslip_code if replacement else None

    try:
        with protect_generation(db, run_code):
            monthly_inputs = {item.employee_id: item.items for item in db.query(PayrollMonthlyInput).filter(
                PayrollMonthlyInput.pay_period == pay_period,
                PayrollMonthlyInput.employee_id.in_([employee.user_id for employee, _, _ in ready_employees]),
            ).all()}
            for employee, compensation, paid_days in ready_employees:
                try:
                    payslip, lines, job = _prepare_document(
                        payroll_run, payroll_admin, employee, compensation, paid_days,
                        period_start, period_end, payment_date, tax_profiles,
                        tax_tds_by_employee, replacement, correction_reason,
                        monthly_inputs.get(employee.user_id, []),
                    )
                    document_jobs.append((payslip, lines, job))
                except (ValueError, ArithmeticError, KeyError, TypeError) as exc:
                    reason = str(exc) if isinstance(exc, ValueError) else "Invalid salary or monthly adjustment data"
                    failed_employees.append({"employee_user_id": str(employee.user_id), "reason": reason})
            # Release the caller's run row lock before rendering. The generation
            # guard remains held, and no incomplete drafts are in the database.
            db.commit()
            preparation_ms = elapsed_ms(started)
            document_started = perf_counter()
            jobs = (((slip, lines), arguments) for slip, lines, arguments in document_jobs)
            successful_ids = []
            with closing(completed_document_jobs(generate_and_store_payslip_pdf, jobs)) as completions:
                for (slip, lines), future in completions:
                    employee_id = str(slip.job_code)
                    stored = None
                    try:
                        stored = future.result()
                        # Recheck the current version under the run row lock. The
                        # unique constraint is a final guard against duplicate drafts.
                        current_run = db.query(nc_payroll_run).filter_by(payroll_run_code=run_code).with_for_update().one()
                        latest = db.query(nc_payslip).filter_by(job_code=slip.job_code, pay_period=pay_period).order_by(nc_payslip.version.desc()).first()
                        if (latest is not None and replacement_code is None) or (replacement_code is not None and (latest is None or latest.payslip_code != replacement_code)):
                            raise ValueError("A newer payslip already exists for this employee")
                        if current_run.lifecycle_status not in ("preparing", "partially_published", "published"):
                            raise ValueError("This payroll run cannot accept payslips")
                        assign_stored_payslip_document(slip, stored)
                        db.add(slip)
                        db.flush()
                        db.add_all(lines)
                        if replacement_published:
                            record_payroll_event(db, actor_user_id=actor_id, action="payslip_correction_draft_created",
                                payroll_run_code=run_code, payslip_code=slip.payslip_code,
                                employee_user_id=slip.job_code, details={"pay_period": pay_period, "version": slip.version,
                                    "supersedes_payslip_code": str(replacement_code), "correction_reason": correction_reason})
                        db.commit()
                        generated += 1
                        successful_ids.append(employee_id)
                    except Exception as exc:
                        db.rollback()
                        if stored is not None:
                            failed_documents.append(stored)
                        if isinstance(exc, (ValueError, PayslipDocumentStorageError)):
                            reason = str(exc)
                        else:
                            logger.exception("Payslip generation failed")
                            reason = "Payslip generation failed. Retry this employee."
                        failed_employees.append({"employee_user_id": employee_id, "reason": reason})
            documents_ms = elapsed_ms(document_started)
            if generated:
                # Preserve the existing aggregated payroll history entry.
                current_run = db.get(nc_payroll_run, run_code)
                record_payroll_event(db, actor_user_id=actor_id,
                    action="employees_added_to_published_payroll" if current_run.lifecycle_status == "published" else "payroll_run_calculated",
                    payroll_run_code=run_code, details={"pay_period": pay_period, "generated_payslip_count": generated,
                        "skipped_employee_count": len(skipped_employees), "failed_employee_count": len(failed_employees),
                        "employee_user_ids": successful_ids})
                db.commit()
            batch_completed = True
    finally:
        # Clean only failed records after releasing the shared storage guard.
        for stored in failed_documents:
            delete_stored_payslip_document(stored)
        log_timing("monthly_generation_batch", started, period=pay_period, ready=len(ready_employees),
                   generated=generated, skipped=len(skipped_employees), failed=len(failed_employees),
                   preparation_ms=preparation_ms, documents_ms=documents_ms,
                   status="failed" if not batch_completed else "partial" if failed_employees and generated else "failed" if failed_employees else "success")

    return PayrollCalculationResult(generated_payslip_count=generated, skipped_employees=skipped_employees,
                                    failed_employees=failed_employees)


def _prepare_document(payroll_run, payroll_admin, employee, compensation, paid_days,
                      period_start, period_end, payment_date, tax_profiles, tax_tds_by_employee,
                      replacement, correction_reason, optional_items):
    earnings, deductions, gross_earnings, total_deductions, net_pay = calculate_basic_salary(
        basic_salary=compensation.basic_salary,
        hra=compensation.hra,
        special_allowance=compensation.special_allowance,
        regular_bonus=compensation.bonus,
        pf_applicable=compensation.pf_applicable,
        pf=compensation.pf,
        professional_tax=compensation.professional_tax,
        tds=tax_tds_by_employee.get(employee.user_id, Decimal("0")),
        tds_source="annual_tax_computation" if tax_profiles[employee.user_id].tax_applicable else "tax_exemption",
        earnings_proration=earnings_proration_factor(paid_days),
    )
    for index, item in enumerate(optional_items):
        if item["kind"] == "display":
            continue
        target = deductions if item["kind"] == "deduction" else earnings
        target.append({"line_key": f"optional_{index}", "label": item["label"],
                       "amount": Decimal(item["amount"]), "source": "monthly_input"})
    gross_earnings = sum((row["amount"] for row in earnings), Decimal("0"))
    total_deductions = sum((row["amount"] for row in deductions), Decimal("0"))
    net_pay = gross_earnings - total_deductions
    if net_pay < 0:
        raise ValueError("Total deductions cannot exceed earnings")
    employer_contributions = []
    if compensation.pf_applicable and Decimal(str(compensation.employer_pf or 0)) > 0:
        employer_contributions.append({"label": "PF (Employer)", "amount": Decimal(str(compensation.employer_pf))})
    payslip = nc_payslip(
        payslip_code=uuid4(),
        job_code=employee.user_id,
        payslip_name=f"Payslip {payroll_run.pay_period}",
        payroll_run_code=payroll_run.payroll_run_code,
        pay_period=payroll_run.pay_period,
        compensation_code=compensation.tid,
        period_start=period_start,
        period_end=period_end,
        payment_date=payment_date,
        paid_days=paid_days,
        lop_days=NO_LOP_DAYS,
        gross_earnings=gross_earnings,
        total_deductions=total_deductions,
        net_pay=net_pay,
        lifecycle_status="draft",
        version=replacement.version + 1 if replacement else 1,
        supersedes_payslip_code=replacement.payslip_code if replacement else None,
        correction_reason=(correction_reason or replacement.correction_reason or 'Regenerated from saved monthly inputs') if replacement else None,
        created_by=payroll_admin.user_id,
    )
    snapshot = _build_snapshot(
        payroll_run=payroll_run,
        employee=employee,
        period_start=period_start,
        period_end=period_end,
        payment_date=payment_date,
        paid_days=paid_days,
        earnings=earnings,
        deductions=deductions,
        employer_contributions=employer_contributions,
        gross_earnings=gross_earnings,
        total_deductions=total_deductions,
        net_pay=net_pay,
    )
    snapshot["tax_applicable"] = tax_profiles[employee.user_id].tax_applicable
    snapshot["tax_exemption_reason"] = tax_profiles[employee.user_id].exemption_reason
    snapshot["optional_items"] = optional_items
    payslip.employee_snapshot = snapshot["employee"]
    payslip.calculation_snapshot = snapshot
    lines = [nc_payslip_line(
        payslip_code=payslip.payslip_code, line_type=line_type, line_key=row["line_key"],
        display_label=row["label"], amount=row["amount"], display_order=index, source=row["source"],
    ) for index, (line_type, row) in enumerate(
        [("earning", row) for row in earnings] + [("deduction", row) for row in deductions], start=1
    )]
    job = dict(snapshot=snapshot, pay_period=payroll_run.pay_period, employee_code=employee.employee_code,
               payslip_code=str(payslip.payslip_code), version=payslip.version)
    return payslip, lines, job
