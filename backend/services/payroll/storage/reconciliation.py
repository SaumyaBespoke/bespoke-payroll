"""Remove unreferenced PDFs from the dedicated payroll document storage."""

import asyncio
import logging
import re
from pathlib import PurePosixPath

from sqlalchemy import select

from database import SessionLocal
from models.payroll.payslips import nc_payslip
from models.payroll.tax import nc_annual_tax_computation
from services.payroll.storage import (
    PROVIDER_GOOGLE_DRIVE, PROVIDER_LOCAL, PROVIDER_S3,
    StoredPayslipDocument, configured_provider, get_payslip_document_store,
)
from services.payroll.storage.config import PROJECT_ROOT
from services.payroll.storage.coordination import try_document_cleanup_lock


logger = logging.getLogger(__name__)
UUID_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
FOLDER_MIME = "application/vnd.google-apps.folder"
PDF_MIME = "application/pdf"


def managed_cloud_path(parts):
    """Recognize only the payslip and annual tax layouts created by Payroll."""
    if len(parts) == 3:
        year, employee, name = parts
        if not re.fullmatch(r"\d{4}", year):
            return False
        prefix = rf"PAYSLIP_{re.escape(employee)}_{year}-(?:0[1-9]|1[0-2])"
    elif len(parts) == 4 and parts[0] == "annual-tax-statements":
        _, year, employee, name = parts
        if not re.fullmatch(r"\d{4}-\d{2}", year):
            return False
        prefix = rf"TAX_STATEMENT_{re.escape(employee)}_{year}"
    else:
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,50}", employee) and
                re.fullmatch(prefix + rf"_v[1-9]\d*(?:_{UUID_PATTERN})?\.pdf", name))


def drive_documents(store):
    gateway = store.gateway

    def walk(folder_id, parts):
        for item in gateway.list_children(folder_id):
            name = item.get("name", "")
            item_id = item.get("id")
            if not item_id:
                continue
            path = (*parts, name)
            if item.get("mimeType") == PDF_MIME and managed_cloud_path(path):
                yield StoredPayslipDocument(PROVIDER_GOOGLE_DRIVE, drive_file_id=item_id)
            elif item.get("mimeType") == FOLDER_MIME:
                if len(path) == 1 and (name == "annual-tax-statements" or re.fullmatch(r"\d{4}", name)):
                    yield from walk(item_id, path)
                elif path[0] == "annual-tax-statements" and len(path) == 2 and re.fullmatch(r"\d{4}-\d{2}", name):
                    yield from walk(item_id, path)
                elif len(path) == (3 if path[0] == "annual-tax-statements" else 2) and re.fullmatch(r"[A-Za-z0-9_-]{1,50}", name):
                    yield from walk(item_id, path)

    yield from walk(store.root_folder_id, ())


def s3_documents(store):
    paginator = store.client.get_paginator("list_objects_v2")
    for prefix in ("payslips/", "annual-tax-statements/"):
        for page in paginator.paginate(Bucket=store.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                key = item["Key"]
                parts = PurePosixPath(key).parts
                if prefix == "payslips/":
                    parts = parts[1:]
                if managed_cloud_path(parts):
                    yield StoredPayslipDocument(PROVIDER_S3, s3_object_key=key)


def local_documents(store):
    for path in store.root.glob("**/*.pdf"):
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(store.root):
            continue
        parts = path.relative_to(store.root).parts
        if not re.fullmatch(UUID_PATTERN + r"(?:\.tmp)?\.pdf", path.name):
            continue
        monthly = len(parts) == 2 and re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", parts[0])
        annual = (len(parts) == 4 and parts[0] == "annual-tax-statements" and
                  re.fullmatch(r"\d{4}-\d{2}", parts[1]) and re.fullmatch(UUID_PATTERN, parts[2]))
        if monthly or annual:
            yield StoredPayslipDocument(PROVIDER_LOCAL, local_path=str(path.resolve()))


def referenced_documents(db):
    """Protect every locator, including superseded and legacy published versions."""
    references = set()

    def add_path(path):
        if not path:
            return
        if path.startswith("gdrive:"):
            references.add(StoredPayslipDocument(PROVIDER_GOOGLE_DRIVE, drive_file_id=path[7:]))
        elif path.startswith("s3:"):
            references.add(StoredPayslipDocument(PROVIDER_S3, s3_object_key=path[3:]))
        else:
            references.add(StoredPayslipDocument(PROVIDER_LOCAL, local_path=str((PROJECT_ROOT / path).resolve())))

    for path, drive_id, s3_key in db.execute(select(
        nc_payslip.payslip_file_path, nc_payslip.payslip_drive_file_id, nc_payslip.payslip_s3_object_key,
    )):
        add_path(path)
        if drive_id:
            references.add(StoredPayslipDocument(PROVIDER_GOOGLE_DRIVE, drive_file_id=drive_id))
        if s3_key:
            references.add(StoredPayslipDocument(PROVIDER_S3, s3_object_key=s3_key))
    for path in db.scalars(select(nc_annual_tax_computation.statement_file_path)):
        add_path(path)
    return references


def reconcile_store(store, documents):
    # Enumerate outside the lock. Re-read the database after the exclusive lock
    # is acquired so uploads that finished while listing are protected.
    candidates = set(documents)
    if not candidates:
        return 0
    with SessionLocal.begin() as db:
        if not try_document_cleanup_lock(db):
            return 0
        orphans = candidates - referenced_documents(db)
        removed = 0
        for document in orphans:
            try:
                store.delete(document)
                removed += 1
            except Exception:
                # The next scan rediscovers objects left behind by failed deletes.
                logger.warning("Payroll orphan PDF cleanup failed; will retry", exc_info=False)
        return removed


def cleanup_failed_document(document):
    """Attempt immediate cleanup only after checking committed database references."""
    if document is None:
        return
    if document.local_path:
        document = StoredPayslipDocument(PROVIDER_LOCAL, local_path=str((PROJECT_ROOT / document.local_path).resolve()))
    try:
        store = get_payslip_document_store(provider=document.provider)
        reconcile_store(store, [document])
    except Exception:
        logger.warning("Payroll PDF rollback cleanup unavailable; will retry", exc_info=False)


def reconcile_documents():
    provider = configured_provider()
    providers = {PROVIDER_LOCAL: local_documents}
    if provider == PROVIDER_GOOGLE_DRIVE:
        providers[provider] = drive_documents
    elif provider == PROVIDER_S3:
        providers[provider] = s3_documents
    result = {}
    for name, listing in providers.items():
        try:
            store = get_payslip_document_store(provider=name)
            result[name] = reconcile_store(store, listing(store))
            if result[name]:
                logger.info("Removed %s unreferenced Payroll PDFs from %s", result[name], name)
        except Exception:
            logger.warning("Payroll PDF cleanup scan failed for %s; will retry", name, exc_info=False)
    return result


async def run_document_cleanup(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(reconcile_documents)
        except Exception:
            logger.warning("Payroll PDF cleanup unavailable; will retry", exc_info=False)
        try:
            await asyncio.wait_for(stop.wait(), timeout=300)
        except TimeoutError:
            pass
