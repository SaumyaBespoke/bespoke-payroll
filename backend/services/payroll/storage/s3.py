"""Private S3 storage using the standard AWS credential chain."""

import os
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from services.payroll.storage.config import PROJECT_ROOT
from services.payroll.storage.types import (
    PROVIDER_S3,
    PayslipDocumentStorageConfigError,
    PayslipDocumentStorageError,
    ResolvedPayslipDocument,
    StoredPayslipDocument,
    payslip_filename,
)

class MissingS3Object(PayslipDocumentStorageError):
    """S3 returned a missing-object response."""


MAX_PDF_BYTES = 20 * 1024 * 1024


class S3PayslipDocumentStore:
    provider = PROVIDER_S3

    def __init__(self):
        self.bucket = os.getenv("PAYSLIP_S3_BUCKET", "").strip()
        if not self.bucket:
            raise PayslipDocumentStorageConfigError("PAYSLIP_S3_BUCKET is required")
        try:
            self.client = boto3.client(
                "s3", region_name=os.getenv("PAYSLIP_S3_REGION") or None,
                config=Config(connect_timeout=5, read_timeout=15, retries={"total_max_attempts": 3}),
            )
        except BotoCoreError as exc:
            raise PayslipDocumentStorageConfigError("S3 client is unavailable") from exc

    def _request(self, operation, key: str, **kwargs):
        try:
            return operation(Bucket=self.bucket, Key=key, **kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "NotFound", "404"}:
                raise MissingS3Object("Payroll PDF is unavailable") from exc
            if exc.response.get("Error", {}).get("Code") in {"PreconditionFailed", "412"}:
                raise PayslipDocumentStorageError("An S3 PDF with this storage key already exists") from exc
            raise PayslipDocumentStorageError("Payroll PDF storage is temporarily unavailable") from exc
        except BotoCoreError as exc:
            raise PayslipDocumentStorageError("Payroll PDF storage is temporarily unavailable") from exc

    def upload_pdf(self, local_path: str | Path, *, key: str) -> StoredPayslipDocument:
        try:
            with (PROJECT_ROOT / local_path).open("rb") as source:
                content = source.read(MAX_PDF_BYTES + 1)
        except OSError as exc:
            raise PayslipDocumentStorageError("Generated payroll PDF is unavailable") from exc
        if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-"):
            raise PayslipDocumentStorageError("Generated payroll PDF is invalid")
        self._request(self.client.put_object, key, Body=content, ContentType="application/pdf", IfNoneMatch="*")
        return StoredPayslipDocument(provider=PROVIDER_S3, s3_object_key=key)

    def upload_from_path(self, local_path: str | Path, *, year: str, employee_code: str,
                         pay_period: str, version: int, payslip_code: str | None = None) -> StoredPayslipDocument:
        filename = payslip_filename(employee_code, pay_period, version, payslip_code=payslip_code)
        key = f"payslips/{year}/{employee_code}/{filename}"
        return self.upload_pdf(local_path, key=key)

    def exists(self, stored: StoredPayslipDocument) -> bool:
        if not stored.s3_object_key:
            return False
        try:
            self._request(self.client.head_object, stored.s3_object_key)
        except MissingS3Object:
            return False
        return True

    def resolve(self, stored: StoredPayslipDocument, *, filename: str) -> ResolvedPayslipDocument:
        if not stored.s3_object_key:
            raise PayslipDocumentStorageError("Payroll PDF is unavailable")
        response = self._request(self.client.get_object, stored.s3_object_key)
        try:
            with response["Body"] as body:
                content = body.read(MAX_PDF_BYTES + 1)
        except (OSError, BotoCoreError) as exc:
            raise PayslipDocumentStorageError("Payroll PDF storage is temporarily unavailable") from exc
        if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-"):
            raise PayslipDocumentStorageError("Payroll PDF is unavailable")
        return ResolvedPayslipDocument(filename=filename, content=content)

    def delete(self, stored: StoredPayslipDocument) -> None:
        if stored.s3_object_key:
            self._request(self.client.delete_object, stored.s3_object_key)
