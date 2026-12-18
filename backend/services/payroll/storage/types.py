"""Shared payslip document storage types."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


PROVIDER_LOCAL = "local"
PROVIDER_GOOGLE_DRIVE = "google_drive"
PROVIDER_S3 = "s3"
SUPPORTED_PROVIDERS = frozenset({PROVIDER_LOCAL, PROVIDER_GOOGLE_DRIVE, PROVIDER_S3})


class PayslipDocumentStorageError(Exception):
    """Safe storage failure. Callers map this to HTTP without leaking internals."""


class PayslipDocumentStorageConfigError(PayslipDocumentStorageError):
    """Missing or invalid storage configuration (credentials, folder, provider)."""


@dataclass(frozen=True)
class StoredPayslipDocument:
    """Locator recorded after a successful store. Used for rollback cleanup."""

    provider: str
    local_path: Optional[str] = None
    drive_file_id: Optional[str] = None
    s3_object_key: Optional[str] = None


@dataclass(frozen=True)
class ResolvedPayslipDocument:
    """Private PDF bytes or a local path ready for download."""

    filename: str
    path: Optional[str] = None
    content: Optional[bytes] = None


def payslip_filename(employee_code: str, pay_period: str, version: int) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", employee_code):
        raise PayslipDocumentStorageError("Invalid employee code for PDF storage")
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", pay_period) or version < 1:
        raise PayslipDocumentStorageError("Invalid pay period or version for PDF storage")
    return f"PAYSLIP_{employee_code}_{pay_period}_v{version}.pdf"
