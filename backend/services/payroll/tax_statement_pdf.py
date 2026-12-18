"""Render an immutable annual tax projection PDF from a published snapshot."""

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from payslips.render_payslip import ROOT as PAYSLIP_ROOT
from payslips.render_payslip import render_pdf, render_template
from fastapi import HTTPException

from services.payroll.pdf_storage import PAYSLIP_STORAGE_ROOT, PROJECT_ROOT, private_pdf_response
from services.payroll.storage import (
    PROVIDER_S3, PayslipDocumentStorageConfigError, PayslipDocumentStorageError,
    StoredPayslipDocument, configured_provider, get_payslip_document_store,
)
from services.payroll.storage.s3 import MissingS3Object

S3_PREFIX = "s3:"


def _money(value) -> str:
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"Rs. {amount:,.2f}"


def generate_tax_statement_pdf(*, computation, employee_name: str) -> str:
    """Write an annual statement to protected payroll storage and return its path."""
    snapshot = computation.calculation_snapshot or {}
    breakdown = snapshot.get("tax_breakdown") or {}
    output_path = PAYSLIP_STORAGE_ROOT / "annual-tax-statements" / computation.tax_year / str(computation.employee_user_id) / f"{computation.tax_computation_code}.pdf"
    context = {
        "employee_name": employee_name, "tax_year": computation.tax_year, "version": computation.version,
        "tax_regime": str(snapshot.get("tax_regime") or "new").title(),
        "actual_earnings_ytd": _money(snapshot.get("actual_earnings_ytd")),
        "projected_earnings_remaining": _money(snapshot.get("projected_earnings_remaining")),
        "projected_annual_income": _money(computation.projected_annual_income), "taxable_income": _money(computation.taxable_income),
        "slab_tax": _money(breakdown.get("slab_tax")), "rebate_amount": _money(breakdown.get("rebate_amount")),
        "surcharge_amount": _money(breakdown.get("surcharge_amount")), "cess_amount": _money(breakdown.get("cess_amount")),
        "projected_annual_tax": _money(computation.projected_annual_tax), "tds_deducted_ytd": _money(computation.tds_deducted_ytd),
        "remaining_tds": _money(computation.remaining_tds), "recommended_monthly_tds": _money(computation.recommended_monthly_tds),
    }
    s3 = get_payslip_document_store(provider=PROVIDER_S3) if configured_provider() == PROVIDER_S3 else None
    temporary_path = output_path.with_suffix(".tmp.pdf")
    try:
        render_pdf(render_template("annual_tax_statement.html", context), PAYSLIP_ROOT / "templates" / "payslip.css", temporary_path)
        if s3 is not None:
            key = f"annual-tax-statements/{computation.tax_year}/{computation.tax_computation_code}.pdf"
            stored = s3.upload_pdf(temporary_path, key=key)
            return S3_PREFIX + stored.s3_object_key
        temporary_path.replace(output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    finally:
        if s3 is not None:
            temporary_path.unlink(missing_ok=True)
    try:
        return output_path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(output_path)


def delete_generated_tax_statement(relative_path: str | None) -> None:
    """Remove a statement if its database transaction cannot be completed."""
    if not relative_path:
        return
    if relative_path.startswith(S3_PREFIX):
        try:
            get_payslip_document_store(provider=PROVIDER_S3).delete(_s3_reference(relative_path))
        except PayslipDocumentStorageError:
            pass
        return
    path = (PROJECT_ROOT / relative_path).resolve()
    try:
        path.relative_to(PAYSLIP_STORAGE_ROOT)
        path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def _s3_reference(locator: str) -> StoredPayslipDocument:
    return StoredPayslipDocument(provider=PROVIDER_S3, s3_object_key=locator.removeprefix(S3_PREFIX))


def serve_tax_statement(locator: str | None, *, filename: str):
    unavailable = "Annual tax statement is unavailable"
    if not locator:
        raise HTTPException(status_code=409, detail=unavailable)
    if locator.startswith(S3_PREFIX):
        try:
            store = get_payslip_document_store(provider=PROVIDER_S3)
            document = store.resolve(_s3_reference(locator), filename=filename)
        except MissingS3Object as exc:
            raise HTTPException(status_code=409, detail=unavailable) from exc
        except (PayslipDocumentStorageConfigError, PayslipDocumentStorageError) as exc:
            raise HTTPException(status_code=503, detail="Annual tax statement storage is temporarily unavailable") from exc
        return private_pdf_response(document.content, filename=filename)
    path = (PROJECT_ROOT / locator).resolve()
    if not path.is_relative_to(PAYSLIP_STORAGE_ROOT) or path.suffix.lower() != ".pdf" or not path.is_file():
        raise HTTPException(status_code=409, detail=unavailable)
    return private_pdf_response(path, filename=filename)
