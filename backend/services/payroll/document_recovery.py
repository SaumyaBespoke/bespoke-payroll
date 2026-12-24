"""Restore a published payslip document using its immutable calculation snapshot."""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from models.payroll.payslips import nc_payslip
from services.payroll.audit import record_payroll_event
from services.payroll.document_cache import preview_cache
from services.payroll.payslip_documents import stored_ref_from_payslip
from services.payroll.pdf_generation import generate_payslip_pdf, delete_generated_payslip
from services.payroll.storage import (
    PROJECT_ROOT, PROVIDER_GOOGLE_DRIVE, PROVIDER_LOCAL, PROVIDER_S3,
    PayslipDocumentStorageError, get_payslip_document_store,
)
from services.payroll.storage.coordination import protect_document_write


def recover_published_payslip(db, *, payslip_code, actor):
    """Restore the existing storage reference without changing a published version."""
    slip = db.scalar(select(nc_payslip).where(nc_payslip.payslip_code == payslip_code).with_for_update())
    if slip is None or slip.lifecycle_status != "published":
        raise HTTPException(404, "Published payslip not found")
    if not slip.pay_period or not slip.calculation_snapshot:
        raise HTTPException(409, "This payslip has no saved calculation snapshot")
    protect_document_write(db)
    try:
        ref = stored_ref_from_payslip(slip)
        if ref is None:
            raise HTTPException(409, "No original storage reference is available to restore")
        preview_cache.invalidate(ref)
        store = get_payslip_document_store(provider=ref.provider)
        if ref.provider == PROVIDER_GOOGLE_DRIVE:
            # A new file ID would invalidate metadata already sent to Nucleus.
            outcome = store.gateway.restore_trashed_pdf(ref.drive_file_id)
            if outcome == "missing":
                raise HTTPException(409, "Original Drive file cannot be restored. A new file ID requires a replacement publication.")
            store.resolve(ref, filename="payslip.pdf")
            if outcome == "available":
                result = {"status": "already_available", "payslip_code": str(slip.payslip_code), "version": slip.version}
                db.rollback()
                return result
        elif store.exists(ref):
            store.resolve(ref, filename="payslip.pdf")
            result = {"status": "already_available", "payslip_code": str(slip.payslip_code), "version": slip.version}
            db.rollback()
            return result
        else:
            temporary_path = generate_payslip_pdf(slip.calculation_snapshot, slip.pay_period, str(uuid4()))
            try:
                if ref.provider == PROVIDER_S3:
                    store.upload_pdf(temporary_path, key=ref.s3_object_key)
                elif ref.provider == PROVIDER_LOCAL:
                    target = (PROJECT_ROOT / ref.local_path).resolve()
                    if not target.is_relative_to(store.root) or target.suffix.lower() != ".pdf":
                        raise HTTPException(409, "Original PDF path is not a valid payroll storage path")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Atomic, exclusive link of the complete rendered file. An
                    # existing file is never overwritten, even during a race.
                    try:
                        target.hardlink_to((PROJECT_ROOT / temporary_path).resolve())
                    except FileExistsError as exc:
                        raise HTTPException(409, "Original path already contains a file") from exc
                store.resolve(ref, filename="payslip.pdf")
            finally:
                delete_generated_payslip(temporary_path)
        record_payroll_event(db, actor_user_id=actor.user_id, action="published_payslip_pdf_recovered",
                             payroll_run_code=slip.payroll_run_code, payslip_code=slip.payslip_code,
                             employee_user_id=slip.job_code, details={"pay_period": slip.pay_period,
                             "version": slip.version, "storage_provider": ref.provider})
        db.commit()
    except (PayslipDocumentStorageError, OSError) as exc:
        db.rollback()
        raise HTTPException(503, "Payslip PDF recovery storage is unavailable") from exc
    except Exception:
        db.rollback()
        raise
    return {"status": "recovered", "payslip_code": str(slip.payslip_code), "version": slip.version}
