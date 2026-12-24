"""Google Drive payslip document storage.

Folder layout under the configured root folder id:

    {year}/{employee_code}/PAYSLIP_{employee_code}_{pay_period}_v{version}_{payslip_code}.pdf

Files stay private to the service account / shared drive. No public ACLs.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path, PurePosixPath
from threading import local
from time import monotonic
from typing import Optional

from google.auth.exceptions import TransportError

from services.payroll.storage import config as storage_config
from services.payroll.storage.config import drive_credentials_path, drive_folder_id
from services.payroll.storage.types import (
    PROVIDER_GOOGLE_DRIVE,
    PayslipDocumentStorageError,
    ResolvedPayslipDocument,
    StoredPayslipDocument,
    payslip_filename,
)

logger = logging.getLogger(__name__)

_PDF_MIME = "application/pdf"
_FOLDER_MIME = "application/vnd.google-apps.folder"
_WRITE_SCOPE = "https://www.googleapis.com/auth/drive"
_FOLDER_CACHE_SECONDS = 60
_drive_clients = local()


class GoogleDrivePayslipDocumentStore:
    """Upload, resolve, verify, and delete payslip PDFs in Google Drive."""

    provider = PROVIDER_GOOGLE_DRIVE

    def __init__(self, gateway=None, *, root_folder_id: str | None = None):
        self._gateway = gateway
        self._root_folder_id = root_folder_id
        self._folder_cache: dict[tuple[str, str], tuple[str, float]] = {}

    @property
    def gateway(self):
        if self._gateway is None:
            self._gateway = drive_gateway_from_environment()
        return self._gateway

    @property
    def root_folder_id(self) -> str:
        if self._root_folder_id is None:
            self._root_folder_id = drive_folder_id()
        return self._root_folder_id

    def upload_from_path(
        self,
        local_path: str | Path,
        *,
        year: str,
        employee_code: str,
        pay_period: str,
        version: int,
        payslip_code: str | None = None,
    ) -> StoredPayslipDocument:
        filename = payslip_filename(employee_code, pay_period, version, payslip_code=payslip_code)
        return self.upload_pdf(local_path, key=f"{year}/{employee_code}/{filename}")

    def upload_pdf(self, local_path: str | Path, *, key: str) -> StoredPayslipDocument:
        """Store a private PDF under a relative path in the configured Shared Drive."""
        document_key = PurePosixPath(key)
        if document_key.is_absolute() or ".." in document_key.parts or document_key.suffix.lower() != ".pdf":
            raise PayslipDocumentStorageError("Invalid payroll document storage path")
        path = Path(local_path)
        if not path.is_absolute():
            path = storage_config.PROJECT_ROOT / path
        path = path.resolve()
        if not path.is_file():
            raise PayslipDocumentStorageError("Generated payslip PDF is unavailable")
        try:
            with path.open("rb") as handle:
                content = handle.read()
        except OSError as exc:
            raise PayslipDocumentStorageError("Generated payslip PDF is unavailable") from exc
        if not content.startswith(b"%PDF-"):
            raise PayslipDocumentStorageError("Generated payslip PDF is unavailable")

        parent = self.root_folder_id
        for folder in document_key.parts[:-1]:
            parent = self._ensure_child_folder(parent, folder)
        try:
            file_id = self.gateway.create_version_pdf(
                parent_id=parent,
                filename=document_key.name,
                content=content,
            )
        except PayslipDocumentStorageError:
            if isinstance(self.gateway, GoogleDrivePayslipGateway):
                self.gateway.folder_cache.clear()
            raise
        except Exception as exc:
            if isinstance(self.gateway, GoogleDrivePayslipGateway):
                self.gateway.folder_cache.clear()
            logger.warning("payslip Drive upload failed", exc_info=False)
            raise PayslipDocumentStorageError("Payslip PDF could not be stored") from exc
        stored = StoredPayslipDocument(
            provider=PROVIDER_GOOGLE_DRIVE,
            drive_file_id=file_id,
        )
        try:
            if not self.exists(stored):
                raise PayslipDocumentStorageError("Payroll PDF could not be verified after upload")
        except Exception:
            try:
                self.delete(stored)
            except Exception:
                logger.warning(
                    "payslip Drive cleanup after failed verify file_id=%s",
                    (file_id or "")[:64],
                    exc_info=False,
                )
            raise
        return stored

    def exists(self, stored: StoredPayslipDocument) -> bool:
        if not stored.drive_file_id:
            return False
        try:
            return self.gateway.file_exists(stored.drive_file_id)
        except PayslipDocumentStorageError:
            raise
        except Exception as exc:
            raise PayslipDocumentStorageError("Payslip PDF storage is temporarily unavailable") from exc

    def resolve(self, stored: StoredPayslipDocument, *, filename: str) -> ResolvedPayslipDocument:
        if not stored.drive_file_id:
            raise PayslipDocumentStorageError("Payslip PDF is unavailable")
        try:
            content = self.gateway.download_pdf(stored.drive_file_id)
        except PayslipDocumentStorageError:
            raise
        except Exception as exc:
            raise PayslipDocumentStorageError("Payslip PDF storage is temporarily unavailable") from exc
        if not content.startswith(b"%PDF-"):
            raise PayslipDocumentStorageError("Payslip PDF is unavailable")
        return ResolvedPayslipDocument(filename=filename, content=content)

    def delete(self, stored: StoredPayslipDocument) -> None:
        if not stored.drive_file_id:
            return
        try:
            self.gateway.delete_file(stored.drive_file_id)
        except Exception:
            logger.warning(
                "payslip Drive delete failed file_id=%s",
                stored.drive_file_id[:64],
                exc_info=False,
            )
            raise

    def _ensure_child_folder(self, parent_id: str, name: str) -> str:
        key = (parent_id, name)
        gateway = self.gateway
        cache = gateway.folder_cache if isinstance(gateway, GoogleDrivePayslipGateway) else self._folder_cache
        cached = cache.get(key)
        if cached and cached[1] > monotonic():
            return cached[0]
        if len(cache) >= 256:
            cache.clear()
        try:
            existing = self.gateway.find_child_folder(parent_id, name)
            if existing:
                cache[key] = (existing, monotonic() + _FOLDER_CACHE_SECONDS)
                return existing
            # Different upload workers may need the same missing folder. Serialize
            # discovery/creation across processes, while allowing uploads to overlap.
            from database import SessionLocal
            from sqlalchemy import text
            with SessionLocal.begin() as db:
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:folder, 0))"),
                           {"folder": f"payroll-drive-folder:{parent_id}:{name}"})
                created = self.gateway.find_child_folder(parent_id, name) or self.gateway.create_folder(parent_id, name)
        except PayslipDocumentStorageError:
            raise
        except Exception as exc:
            raise PayslipDocumentStorageError("Payslip PDF storage is temporarily unavailable") from exc
        cache[key] = (created, monotonic() + _FOLDER_CACHE_SECONDS)
        return created


def drive_gateway_from_environment():
    """Reuse the Drive transport and credentials within each worker thread."""
    credentials_path = drive_credentials_path()
    folder_id = drive_folder_id()
    credential_file = Path(credentials_path).resolve()
    stat = credential_file.stat()
    configuration = (credential_file, stat.st_mtime_ns, stat.st_size, folder_id)
    cached = getattr(_drive_clients, "gateway", None)
    if cached is not None and _drive_clients.configuration == configuration:
        return cached
    try:
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise PayslipDocumentStorageError(
            "Google Drive client libraries are not installed"
        ) from exc
    credentials = service_account.Credentials.from_service_account_file(
        credentials_path,
        scopes=[_WRITE_SCOPE],
    )
    transport = AuthorizedHttp(credentials, http=httplib2.Http(timeout=20))
    client = build("drive", "v3", http=transport, cache_discovery=False)
    gateway = GoogleDrivePayslipGateway(client, folder_id)
    _drive_clients.configuration = configuration
    _drive_clients.gateway = gateway
    return gateway


class GoogleDrivePayslipGateway:
    """Thin Drive v3 wrapper used by the payslip document store."""

    def __init__(self, client, root_folder_id: str):
        self._client = client
        self.root_folder_id = root_folder_id
        self.folder_cache: dict[tuple[str, str], tuple[str, float]] = {}

    def _execute_read(self, request):
        """Retry a transient connection failure on a read-only Drive request."""
        try:
            return request.execute()
        except (TimeoutError, ConnectionError, TransportError):
            return request.execute()

    def list_children(self, parent_id: str):
        """List all active folders and documents directly below a payroll folder."""
        token = None
        while True:
            response = self._execute_read(self._client.files().list(
                q=f"'{parent_id}' in parents and trashed = false",
                fields="nextPageToken,files(id,name,mimeType)", pageSize=1000,
                pageToken=token, supportsAllDrives=True, includeItemsFromAllDrives=True,
            ))
            yield from response.get("files", [])
            token = response.get("nextPageToken")
            if not token:
                return

    @staticmethod
    def _storage_error(error: Exception, fallback: str) -> PayslipDocumentStorageError:
        if isinstance(error, (TimeoutError, ConnectionError, TransportError)):
            return PayslipDocumentStorageError("Google Drive connection unavailable. Please retry when Drive is reachable.")
        status = getattr(getattr(error, "resp", None), "status", None)
        if status in (401, 403):
            return PayslipDocumentStorageError("Google Drive denied access. Check the configured service account and folder permissions.")
        if status == 404:
            return PayslipDocumentStorageError("Google Drive folder or file is unavailable. Check the configured storage folder.")
        return PayslipDocumentStorageError(fallback)

    def find_child_folder(self, parent_id: str, name: str) -> Optional[str]:
        safe_name = name.replace("'", "\\'")
        query = (
            f"'{parent_id}' in parents and name = '{safe_name}' "
            f"and mimeType = '{_FOLDER_MIME}' and trashed = false"
        )
        try:
            response = self._execute_read(
                self._client.files()
                .list(
                    q=query,
                    fields="files(id, name)",
                    pageSize=10,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
            )
        except Exception as exc:
            raise self._storage_error(exc, "Payslip PDF storage is temporarily unavailable") from exc
        files = response.get("files") or []
        if not files:
            return None
        return files[0].get("id")

    def create_folder(self, parent_id: str, name: str) -> str:
        try:
            created = (
                self._client.files()
                .create(
                    body={
                        "name": name,
                        "mimeType": _FOLDER_MIME,
                        "parents": [parent_id],
                    },
                    fields="id",
                    supportsAllDrives=True,
                )
                .execute()
            )
        except Exception as exc:
            raise self._storage_error(exc, "Payslip PDF storage is temporarily unavailable") from exc
        folder_id = created.get("id")
        if not folder_id:
            raise PayslipDocumentStorageError("Payslip PDF storage is temporarily unavailable")
        return folder_id

    def find_child_file(self, parent_id: str, name: str) -> Optional[str]:
        safe_name = name.replace("'", "\\'")
        query = (
            f"'{parent_id}' in parents and name = '{safe_name}' "
            f"and mimeType = '{_PDF_MIME}' and trashed = false"
        )
        try:
            response = self._execute_read(
                self._client.files()
                .list(
                    q=query,
                    fields="files(id, name)",
                    pageSize=10,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                    orderBy="createdTime asc",
                )
            )
        except Exception as exc:
            raise self._storage_error(exc, "Payslip PDF storage is temporarily unavailable") from exc
        files = response.get("files") or []
        if not files:
            return None
        return files[0].get("id")

    def create_version_pdf(self, *, parent_id: str, filename: str, content: bytes) -> str:
        """Keep any existing same-version PDF intact."""
        if self.find_child_file(parent_id, filename):
            raise PayslipDocumentStorageError("A Drive PDF with this employee, period and version already exists")
        return self.upload_pdf(parent_id=parent_id, filename=filename, content=content)

    def upload_pdf(self, *, parent_id: str, filename: str, content: bytes) -> str:
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(content), mimetype=_PDF_MIME, resumable=False)
        try:
            created = (
                self._client.files()
                .create(
                    body={
                        "name": filename,
                        "parents": [parent_id],
                        "mimeType": _PDF_MIME,
                    },
                    media_body=media,
                    fields="id",
                    supportsAllDrives=True,
                )
                .execute()
            )
        except Exception as exc:
            raise self._storage_error(exc, "Payslip PDF could not be stored") from exc
        file_id = created.get("id")
        if not file_id:
            raise PayslipDocumentStorageError("Payslip PDF could not be stored")
        return file_id

    def file_exists(self, file_id: str) -> bool:
        try:
            metadata = self._execute_read(
                self._client.files()
                .get(
                    fileId=file_id,
                    fields="id, mimeType, trashed",
                    supportsAllDrives=True,
                )
            )
        except Exception as exc:
            raise self._storage_error(exc, "Payslip PDF storage is temporarily unavailable") from exc
        if metadata.get("trashed") is True:
            return False
        return (metadata.get("mimeType") or "") == _PDF_MIME

    def restore_trashed_pdf(self, file_id: str) -> str:
        """Restore the original PDF ID, or report whether it already exists."""
        try:
            metadata = self._execute_read(self._client.files().get(
                fileId=file_id, fields="id,mimeType,trashed", supportsAllDrives=True,
            ))
            if metadata.get("mimeType") != _PDF_MIME:
                return "missing"
            if not metadata.get("trashed"):
                return "available"
            self._client.files().update(
                fileId=file_id, body={"trashed": False}, supportsAllDrives=True,
            ).execute()
            return "restored"
        except Exception as exc:
            if getattr(getattr(exc, "resp", None), "status", None) == 404:
                return "missing"
            raise self._storage_error(exc, "Payslip PDF storage is temporarily unavailable") from exc

    def download_pdf(self, file_id: str) -> bytes:
        from googleapiclient.http import MediaIoBaseDownload

        if not self.file_exists(file_id):
            raise PayslipDocumentStorageError("Payslip PDF is unavailable")
        try:
            request = self._client.files().get_media(fileId=file_id)
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request)
            finished = False
            while not finished:
                _, finished = downloader.next_chunk()
        except PayslipDocumentStorageError:
            raise
        except Exception as exc:
            raise PayslipDocumentStorageError(
                "Payslip PDF storage is temporarily unavailable"
            ) from exc
        return buffer.getvalue()

    def delete_file(self, file_id: str) -> None:
        """Move a payslip PDF to trash (Shared Drive–compatible cleanup).

        Service accounts on Shared Drives often have ``canTrash=true`` but
        ``canDelete=false``, so permanent ``files().delete()`` fails. Trashing
        removes the object from active folder listings used by upload/exists.
        """
        try:
            self._client.files().update(
                fileId=file_id,
                body={"trashed": True},
                supportsAllDrives=True,
            ).execute()
        except Exception as exc:
            raise PayslipDocumentStorageError(
                "Payslip PDF storage is temporarily unavailable"
            ) from exc
