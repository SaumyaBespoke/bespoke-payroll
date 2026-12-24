"""Attach, resolve, and delete payslip PDFs through the configured store.

PDF bytes are still produced by ``generate_payslip_pdf``. This module only
persists and retrieves them through local, Google Drive or S3 storage.

Storage locators (coordinated with migration ``20261121_22`` and the
``nc_payslip`` ORM mapping):

- Local: ``payslip_storage_provider='local'`` and ``payslip_file_path``.
- Drive: ``payslip_storage_provider='google_drive'`` and ``payslip_drive_file_id``
  (``payslip_file_path`` is NULL).
- Transitional read support remains for legacy ``gdrive:<file_id>`` values in
  ``payslip_file_path`` created before the migration cutover.

Replacement retention: creating a corrected replacement draft attaches a new
PDF for the new payslip version. The superseded payslip's stored PDF is
retained for auditability and is not deleted automatically.

Historical Drive documents remain resolvable when the default provider is
``local``, provided ``PAYSLIP_GOOGLE_DRIVE_*`` credentials are configured.
"""

from __future__ import annotations

from contextlib import closing

import logging
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from services.payroll.pdf_generation import delete_generated_payslip, generate_payslip_pdf
from services.payroll.document_pipeline import UPLOAD_CONCURRENCY, completed_document_jobs, upload_slots
from services.payroll.document_cache import preview_cache
from services.payroll.timing import timed_operation
from services.payroll.storage import (
    PROJECT_ROOT,
    PROVIDER_GOOGLE_DRIVE,
    PROVIDER_LOCAL,
    PROVIDER_S3,
    PayslipDocumentStorageConfigError,
    PayslipDocumentStorageError,
    ResolvedPayslipDocument,
    StoredPayslipDocument,
    get_payslip_document_store,
)

logger = logging.getLogger(__name__)

GDRIVE_LOCATOR_PREFIX = "gdrive:"


def encode_drive_locator(file_id: str) -> str:
    return f"{GDRIVE_LOCATOR_PREFIX}{file_id}"


def _normalize_optional_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_payslip_locator(payslip) -> tuple[str | None, str | None]:
    """Return ``(provider, locator)`` from the payslip row.

    Dedicated ``payslip_storage_provider`` / ``payslip_drive_file_id`` values are
    authoritative when the provider column is set. Contradictory combinations
    and empty Drive identifiers raise ``PayslipDocumentStorageError``.
    """
    provider = _normalize_optional_text(getattr(payslip, "payslip_storage_provider", None))
    if provider is not None:
        provider = provider.lower()
    drive_id = _normalize_optional_text(getattr(payslip, "payslip_drive_file_id", None))
    s3_key = _normalize_optional_text(getattr(payslip, "payslip_s3_object_key", None))
    path = _normalize_optional_text(getattr(payslip, "payslip_file_path", None))

    if provider == PROVIDER_S3:
        if not s3_key or drive_id or path:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is invalid")
        return PROVIDER_S3, s3_key
    if s3_key:
        raise PayslipDocumentStorageError("Payslip PDF storage locator is inconsistent")

    if provider == PROVIDER_GOOGLE_DRIVE:
        if not drive_id:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is invalid")
        if path is not None:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is inconsistent")
        return PROVIDER_GOOGLE_DRIVE, drive_id

    if provider == PROVIDER_LOCAL:
        if drive_id is not None:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is inconsistent")
        if not path or path.startswith(GDRIVE_LOCATOR_PREFIX):
            raise PayslipDocumentStorageError("Payslip PDF storage locator is invalid")
        return PROVIDER_LOCAL, path

    if provider is not None:
        raise PayslipDocumentStorageError("Payslip PDF storage locator is invalid")

    # Transitional / pre-migration rows (provider unset).
    if path and path.startswith(GDRIVE_LOCATOR_PREFIX):
        file_id = path[len(GDRIVE_LOCATOR_PREFIX) :]
        if not file_id:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is invalid")
        if drive_id is not None and drive_id != file_id:
            raise PayslipDocumentStorageError("Payslip PDF storage locator is inconsistent")
        return PROVIDER_GOOGLE_DRIVE, file_id

    if drive_id is not None and path is None:
        # Dedicated Drive id without provider (partial row) — treat as Drive.
        return PROVIDER_GOOGLE_DRIVE, drive_id

    if drive_id is not None and path is not None:
        raise PayslipDocumentStorageError("Payslip PDF storage locator is inconsistent")

    if path:
        return PROVIDER_LOCAL, path
    return None, None


def payslip_has_document(payslip) -> bool:
    """Return whether the payslip row names a valid document locator."""
    try:
        provider, locator = parse_payslip_locator(payslip)
    except PayslipDocumentStorageError:
        return False
    return bool(provider and locator)


def stored_ref_from_payslip(payslip) -> StoredPayslipDocument | None:
    provider, locator = parse_payslip_locator(payslip)
    if provider == PROVIDER_LOCAL and locator:
        return StoredPayslipDocument(provider=PROVIDER_LOCAL, local_path=locator)
    if provider == PROVIDER_GOOGLE_DRIVE and locator:
        return StoredPayslipDocument(provider=PROVIDER_GOOGLE_DRIVE, drive_file_id=locator)
    if provider == PROVIDER_S3 and locator:
        return StoredPayslipDocument(provider=PROVIDER_S3, s3_object_key=locator)
    return None


def attach_generated_payslip_pdf(payslip, *, snapshot: dict, pay_period: str, employee_code: str | int, store=None) -> StoredPayslipDocument:
    stored = generate_and_store_payslip_pdf(snapshot=snapshot, pay_period=pay_period,
        employee_code=employee_code, payslip_code=str(payslip.payslip_code), version=payslip.version, store=store)
    try:
        assign_stored_payslip_document(payslip, stored)
    except Exception:
        delete_stored_payslip_document(stored, store=store or get_payslip_document_store(provider=stored.provider))
        raise
    return stored


def generate_and_store_payslip_pdf(*, snapshot: dict, pay_period: str, employee_code: str | int,
                                  payslip_code: str, version: int, store=None) -> StoredPayslipDocument:
    """Render and store a document using plain values, without touching ORM state."""
    document_store = store or get_payslip_document_store()
    local_path = generate_payslip_pdf(snapshot, pay_period, payslip_code)
    uploaded = None
    try:
        if document_store.provider == PROVIDER_LOCAL:
            document_store.verify_local_path(local_path)
            return StoredPayslipDocument(provider=PROVIDER_LOCAL, local_path=local_path)
        with upload_slots, timed_operation("monthly_pdf_upload", period=pay_period, provider=document_store.provider):
            uploaded = document_store.upload_from_path(local_path, year=pay_period.split("-", 1)[0],
                employee_code=str(employee_code), pay_period=pay_period, version=version, payslip_code=payslip_code)
        if uploaded.provider == PROVIDER_S3 and not uploaded.s3_object_key:
            raise PayslipDocumentStorageError("Payslip PDF could not be stored")
        if uploaded.provider == PROVIDER_GOOGLE_DRIVE and not uploaded.drive_file_id:
            raise PayslipDocumentStorageError("Payslip PDF could not be stored")
        if store is None:
            preview_cache.remember_file(uploaded, PROJECT_ROOT / local_path)
        return uploaded
    except Exception:
        if uploaded is not None:
            _best_effort_delete_uploaded(uploaded, store=document_store)
        if document_store.provider == PROVIDER_LOCAL:
            delete_generated_payslip(local_path)
        raise
    finally:
        if document_store.provider != PROVIDER_LOCAL:
            delete_generated_payslip(local_path)


def assign_stored_payslip_document(payslip, stored: StoredPayslipDocument):
    if stored.provider == PROVIDER_LOCAL:
        _assign_local_locator(payslip, stored.local_path)
    elif stored.provider == PROVIDER_S3:
        payslip.payslip_storage_provider = PROVIDER_S3
        payslip.payslip_s3_object_key = stored.s3_object_key
        payslip.payslip_drive_file_id = None
        payslip.payslip_file_path = None
    else:
        _assign_drive_locator(payslip, stored.drive_file_id)


def _best_effort_delete_uploaded(stored: StoredPayslipDocument, *, store=None) -> None:
    try:
                delete_stored_payslip_document(stored, store=store)
    except Exception:
        logger.warning(
            "payslip cloud orphan cleanup failed provider=%s",
            stored.provider,
            exc_info=False,
        )


def _supports_dedicated_storage_columns(payslip) -> bool:
    table = getattr(getattr(payslip, "__class__", None), "__table__", None)
    if table is None:
        return False
    return (
        "payslip_storage_provider" in table.c
        and "payslip_drive_file_id" in table.c
    )


def _assign_local_locator(payslip, local_path: str) -> None:
    if _supports_dedicated_storage_columns(payslip):
        payslip.payslip_storage_provider = PROVIDER_LOCAL
        payslip.payslip_drive_file_id = None
        payslip.payslip_s3_object_key = None
    payslip.payslip_file_path = local_path


def _assign_drive_locator(payslip, file_id: str | None) -> None:
    normalized = _normalize_optional_text(file_id)
    if not normalized:
        raise PayslipDocumentStorageError("Payslip PDF could not be stored")
    if _supports_dedicated_storage_columns(payslip):
        payslip.payslip_storage_provider = PROVIDER_GOOGLE_DRIVE
        payslip.payslip_drive_file_id = normalized
        payslip.payslip_s3_object_key = None
        payslip.payslip_file_path = None
        return
    # Fallback for non-ORM test doubles without mapped columns.
    payslip.payslip_file_path = encode_drive_locator(normalized)


def delete_stored_payslip_document(stored: StoredPayslipDocument | None, *, store=None) -> None:
    """Best-effort cleanup after a failed database commit."""
    if stored is None:
        return
    preview_cache.invalidate(stored)
    if store is None:
        from services.payroll.storage.reconciliation import cleanup_failed_document
        cleanup_failed_document(stored)
        return
    if stored.provider == PROVIDER_LOCAL:
        delete_generated_payslip(stored.local_path)
        return
    document_store = store or get_payslip_document_store(provider=stored.provider)
    try:
        document_store.delete(stored)
    except Exception:
        logger.warning(
            "payslip cloud delete failed provider=%s",
            stored.provider,
            exc_info=False,
        )


def _document_reference(payslip, unavailable_detail):
    try:
        ref = stored_ref_from_payslip(payslip)
    except PayslipDocumentStorageError as exc:
        raise HTTPException(status_code=409, detail=unavailable_detail) from exc
    if ref is None:
        raise HTTPException(status_code=409, detail=unavailable_detail)
    filename = f"{getattr(payslip, 'payslip_name', None) or 'payslip'}.pdf"
    if not filename.lower().endswith(".pdf"):
        filename = f"{filename}.pdf"
    return ref, filename


def _load_document_reference(ref, filename, *, unavailable_detail, store=None, use_preview_cache=False):
    try:
        def resolve():
            # Defer client creation until a cache miss or a fresh download.
            document_store = store or get_payslip_document_store(provider=ref.provider)
            with timed_operation("monthly_pdf_retrieval", provider=ref.provider):
                return document_store.resolve(ref, filename=filename)

        if use_preview_cache and ref.provider != PROVIDER_LOCAL and store is None:
            content = preview_cache.load(ref, lambda: resolve().content)
            return ResolvedPayslipDocument(filename=filename, content=content)
        return resolve()
    except PayslipDocumentStorageConfigError as exc:
        raise HTTPException(
            status_code=503,
            detail="Payslip PDF storage is temporarily unavailable",
        ) from exc
    except PayslipDocumentStorageError as exc:
        detail = str(exc)
        if "temporarily unavailable" in detail.lower():
            raise HTTPException(
                status_code=503,
                detail="Payslip PDF storage is temporarily unavailable",
            ) from exc
        raise HTTPException(status_code=409, detail=unavailable_detail) from exc


def load_payslip_document(
    payslip, *, unavailable_detail="Payslip PDF is unavailable", store=None, use_preview_cache=False,
) -> ResolvedPayslipDocument:
    """Load a private PDF for download, preview or publication verification."""
    ref, filename = _document_reference(payslip, unavailable_detail)
    return _load_document_reference(ref, filename, unavailable_detail=unavailable_detail,
                                    store=store, use_preview_cache=use_preview_cache)


def _verify_document_reference(*, ref, filename, unavailable_detail, store=None):
    # Share the cloud I/O capacity with uploads. Publication always checks
    # actual storage, including PDF readability, even when a preview is cached.
    with upload_slots:
        document = _load_document_reference(ref, filename, unavailable_detail=unavailable_detail, store=store)
    if store is None and document.content is not None:
        # Use the freshly verified bytes for later previews; verification
        # itself always performs a fresh storage read.
        preview_cache.put(ref, document.content)


def verify_payslip_document_available(
    payslip, *, unavailable_detail="Payslip PDF is unavailable", store=None,
) -> None:
    ref, filename = _document_reference(payslip, unavailable_detail)
    _verify_document_reference(ref=ref, filename=filename, unavailable_detail=unavailable_detail, store=store)


def verify_payslip_documents_available(payslips, *, unavailable_detail):
    # Resolve ORM values on the database thread. Workers only read storage.
    jobs = []
    for payslip in payslips:
        ref, filename = _document_reference(payslip, unavailable_detail)
        jobs.append((None, {"ref": ref, "filename": filename, "unavailable_detail": unavailable_detail}))

    # A failed check aborts this publication selection. Cancel unscheduled
    # verification work and let already-running reads finish before returning.
    with closing(completed_document_jobs(_verify_document_reference, jobs, limit=UPLOAD_CONCURRENCY)) as checks:
        for _, future in checks:
            future.result()


def serve_payslip_pdf(
    payslip,
    *,
    unavailable_detail: str = "Payslip PDF is unavailable",
    filename: str | None = None,
    store=None,
    inline: bool = False,
) -> Response:
    """Return a private PDF response for local or Drive storage."""
    document = load_payslip_document(
        payslip,
        unavailable_detail=unavailable_detail,
        store=store,
        use_preview_cache=inline,
    )
    download_name = filename or document.filename
    headers = {
        "Cache-Control": "no-store, private, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
        "X-Content-Type-Options": "nosniff",
    }
    if document.path:
        return FileResponse(
            path=document.path,
            filename=download_name,
            media_type="application/pdf",
            content_disposition_type="inline" if inline else "attachment",
            headers=headers,
        )
    if document.content is None:
        raise HTTPException(status_code=409, detail=unavailable_detail)
    disposition = "inline" if inline else "attachment"
    headers["Content-Disposition"] = f'{disposition}; filename="{Path(download_name).name}"'
    return Response(content=document.content, media_type="application/pdf", headers=headers)
