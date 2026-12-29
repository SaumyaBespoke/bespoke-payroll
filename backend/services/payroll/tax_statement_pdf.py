"""Render an immutable annual tax projection PDF from a published snapshot."""

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tempfile import TemporaryDirectory
import re
from uuid import uuid4

from payslips.employer import employer_details
from payslips.render_payslip import ROOT as PAYSLIP_ROOT
from payslips.render_payslip import render_pdf, render_template
from fastapi import HTTPException

from services.payroll.pdf_storage import PAYSLIP_STORAGE_ROOT, PROJECT_ROOT, private_pdf_response
from services.payroll.storage import (
    PROVIDER_GOOGLE_DRIVE, PROVIDER_LOCAL, PROVIDER_S3, PayslipDocumentStorageError,
    StoredPayslipDocument, configured_provider, get_payslip_document_store,
)
from services.payroll.storage.s3 import MissingS3Object
from services.payroll.document_pipeline import upload_slots
from services.payroll.document_cache import preview_cache
from services.payroll.timing import timed_operation

S3_PREFIX = "s3:"
DRIVE_PREFIX = "gdrive:"


def _money(value) -> str:
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"Rs. {amount:,.2f}"


def store_tax_statement_pdf(*, computation, employee_code: str, local_path: Path, store) -> str:
    """Upload the statement to its own versioned folder or S3 prefix."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", employee_code):
        raise PayslipDocumentStorageError("Invalid employee code for tax statement storage")
    if not re.fullmatch(r"\d{4}-\d{2}", computation.tax_year) or computation.version < 1:
        raise PayslipDocumentStorageError("Invalid annual tax statement storage path")
    filename = f"TAX_STATEMENT_{employee_code}_{computation.tax_year}_v{computation.version}_{uuid4()}.pdf"
    key = f"annual-tax-statements/{computation.tax_year}/{employee_code}/{filename}"
    with upload_slots, timed_operation("annual_tax_pdf_upload", tax_year=computation.tax_year, provider=store.provider):
        stored = store.upload_pdf(local_path, key=key)
    if stored.provider == PROVIDER_S3 and stored.s3_object_key:
        preview_cache.remember_file(stored, local_path)
        return S3_PREFIX + stored.s3_object_key
    if stored.provider == PROVIDER_GOOGLE_DRIVE and stored.drive_file_id:
        preview_cache.remember_file(stored, local_path)
        return DRIVE_PREFIX + stored.drive_file_id
    raise PayslipDocumentStorageError("Annual tax statement storage reference is unavailable")


def _render_tax_statement(computation, employee_name: str, output_path: Path, *, preview: bool = False):
    snapshot = computation.calculation_snapshot or {}
    breakdown = snapshot.get("tax_breakdown") or {}
    context = {
        "employer": employer_details(),
        "preview": preview,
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
    with timed_operation("annual_tax_pdf_render", tax_year=computation.tax_year, preview=preview):
        render_pdf(render_template("annual_tax_statement.html", context), PAYSLIP_ROOT / "templates" / "payslip.css", output_path)


def preview_tax_statement_pdf(*, computation, employee_name: str) -> bytes:
    """Render the calculation for admin review, without storing a draft document."""
    def render():
        with TemporaryDirectory() as directory:
            path = Path(directory) / "tax-preview.pdf"
            _render_tax_statement(computation, employee_name, path, preview=True)
            return path.read_bytes()

    key = ("annual-tax-preview", str(computation.tax_computation_code), employee_name)
    return preview_cache.load(key, render)


def generate_tax_statement_pdf(*, computation, employee_name: str, employee_code: str) -> str:
    """Write an annual statement to protected payroll storage and return its path."""
    output_path = PAYSLIP_STORAGE_ROOT / "annual-tax-statements" / computation.tax_year / str(computation.employee_user_id) / f"{computation.tax_computation_code}.pdf"
    provider = configured_provider()
    store = get_payslip_document_store(provider=provider) if provider != PROVIDER_LOCAL else None
    temporary_path = output_path.with_suffix(".tmp.pdf")
    try:
        _render_tax_statement(computation, employee_name, temporary_path)
        if store is not None:
            return store_tax_statement_pdf(computation=computation, employee_code=employee_code, local_path=temporary_path, store=store)
        temporary_path.replace(output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    finally:
        if store is not None:
            temporary_path.unlink(missing_ok=True)
    try:
        return output_path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(output_path)


def delete_generated_tax_statement(relative_path: str | None) -> None:
    """Remove a statement if its database transaction cannot be completed."""
    if not relative_path:
        return
    stored = _cloud_reference(relative_path)
    if stored is None:
        stored = StoredPayslipDocument(PROVIDER_LOCAL, local_path=relative_path)
    preview_cache.invalidate(stored)
    from services.payroll.storage.reconciliation import cleanup_failed_document
    cleanup_failed_document(stored)


def _cloud_reference(locator: str) -> StoredPayslipDocument | None:
    if locator.startswith(S3_PREFIX):
        return StoredPayslipDocument(provider=PROVIDER_S3, s3_object_key=locator.removeprefix(S3_PREFIX))
    if locator.startswith(DRIVE_PREFIX):
        return StoredPayslipDocument(provider=PROVIDER_GOOGLE_DRIVE, drive_file_id=locator.removeprefix(DRIVE_PREFIX))
    return None


def local_tax_statement_path(locator: str) -> Path:
    path = (PROJECT_ROOT / locator).resolve()
    if not path.is_relative_to(PAYSLIP_STORAGE_ROOT) or path.suffix.lower() != ".pdf" or not path.is_file():
        raise PayslipDocumentStorageError("Annual tax statement is unavailable")
    return path


def serve_tax_statement(locator: str | None, *, filename: str, preview: bool = False):
    unavailable = "Annual tax statement is unavailable"
    if not locator:
        raise HTTPException(status_code=409, detail=unavailable)
    stored = _cloud_reference(locator)
    if stored is not None:
        try:
            def resolve():
                store = get_payslip_document_store(provider=stored.provider)
                with timed_operation("annual_tax_pdf_retrieval", provider=stored.provider):
                    return store.resolve(stored, filename=filename).content

            content = preview_cache.load(stored, resolve) if preview else resolve()
        except MissingS3Object as exc:
            raise HTTPException(status_code=409, detail=unavailable) from exc
        except PayslipDocumentStorageError as exc:
            raise HTTPException(status_code=503, detail="Annual tax statement storage is temporarily unavailable") from exc
        return private_pdf_response(content, filename=filename)
    try:
        return private_pdf_response(local_tax_statement_path(locator), filename=filename)
    except PayslipDocumentStorageError as exc:
        raise HTTPException(status_code=409, detail=unavailable) from exc
