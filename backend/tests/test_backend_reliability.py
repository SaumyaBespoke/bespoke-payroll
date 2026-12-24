import asyncio
import hashlib
import io
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock
from concurrent.futures import ThreadPoolExecutor
from time import sleep
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema, DropSchema
from sqlalchemy.orm import sessionmaker

import main  # Register ORM models.
import security
from database import Base, engine
from endpoints.standalone import staff_logout
from endpoints.payroll.compensation import createCompensationVersion
from schemas.payroll.compensation import CreateCompensationVersionRequest
from models.employeeDetails import nc_EmployeeDetails
from models.compensationDetails import nc_CompensationDetails
from models.payroll.runs import nc_payroll_run, PayrollGenerationJob
from schemas.payroll.runs import CalculatePayrollRunRequest
from models.payroll.audit import nc_payroll_audit_event
from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.payslips import nc_payslip
from models.payroll.payslip_lines import nc_payslip_line
from models.payroll.settings import PayrollEmployeeSync
from models.payroll.tax import nc_annual_tax_computation, nc_employee_tax_profile, nc_tax_policy_version
from models.user import nc_user
from services.nucleus import NucleusError
from services.password_auth import hash_password, verify_password
from services.password_policy import password_problems
from services.payroll import calculation, document_recovery, employee_sync, generation_jobs, nucleus_sync, payslip_documents, workflow
from services.payroll.document_pipeline import UPLOAD_CONCURRENCY
from services.payroll.storage.coordination import generation_in_progress, protect_generation
from services.payroll.orchestration_view import prune_finished_generation_jobs
from services.payroll.document_cache import PdfPreviewCache
from services.payroll.calculation import resolve_payment_date
from services.payroll.tax_workflow import create_salary_only_tax_draft
from services.payroll.storage import google_drive, reconciliation
from services.payroll.storage.s3 import S3PayslipDocumentStore
from services.payroll.storage.local import LocalPayslipDocumentStore
from services.payroll.storage.types import StoredPayslipDocument, ResolvedPayslipDocument, PayslipDocumentStorageError
from services.payroll import tax_statement_pdf
from services.payroll.tax_statement_pdf import store_tax_statement_pdf


class SecurityAndStorageTests(TestCase):
    def test_drive_client_is_reused_per_thread_and_replaced_when_configuration_changes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test-credentials.json"
            path.write_text("fixture", encoding="utf-8")
            with patch.object(google_drive, "drive_credentials_path", return_value=str(path)), \
                    patch.object(google_drive, "drive_folder_id", return_value="fixture-folder"), \
                    patch("google.oauth2.service_account.Credentials.from_service_account_file"), \
                    patch("google_auth_httplib2.AuthorizedHttp"), \
                    patch("googleapiclient.discovery.build") as build:
                first = google_drive.drive_gateway_from_environment()
                self.assertIs(google_drive.drive_gateway_from_environment(), first)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    other = pool.submit(google_drive.drive_gateway_from_environment).result()
                self.assertIsNot(other, first)
                path.write_text("rotated fixture", encoding="utf-8")
                self.assertIsNot(google_drive.drive_gateway_from_environment(), first)
                self.assertEqual(build.call_count, 3)

    def test_drive_folder_lookup_is_reused_across_documents_and_expires(self):
        gateway = google_drive.GoogleDrivePayslipGateway(Mock(), "root")
        first = google_drive.GoogleDrivePayslipDocumentStore(gateway, root_folder_id="root")
        second = google_drive.GoogleDrivePayslipDocumentStore(gateway, root_folder_id="root")
        with patch.object(gateway, "find_child_folder", return_value="year-folder") as lookup:
            with patch.object(google_drive, "monotonic", return_value=100):
                self.assertEqual(first._ensure_child_folder("root", "2026"), "year-folder")
                self.assertEqual(second._ensure_child_folder("root", "2026"), "year-folder")
                lookup.assert_called_once_with("root", "2026")
            with patch.object(google_drive, "monotonic", return_value=200):
                self.assertEqual(second._ensure_child_folder("root", "2026"), "year-folder")
                self.assertEqual(lookup.call_count, 2)

    def test_pdf_preview_cache_expires_and_evicts(self):
        cache = PdfPreviewCache(ttl_seconds=60, max_bytes=10, max_entries=2)
        with patch("services.payroll.document_cache.monotonic", return_value=100):
            cache.put("first", b"12345")
            cache.put("second", b"67890")
            self.assertEqual(cache.get("first"), b"12345")
            cache.put("third", b"abcde")
            self.assertIsNone(cache.get("second"))
            self.assertEqual(cache.get("third"), b"abcde")
        with patch("services.payroll.document_cache.monotonic", return_value=161):
            self.assertIsNone(cache.get("first"))
            self.assertEqual(cache.size, 0)

    def test_pdf_preview_cache_cleans_up_without_another_request(self):
        cache = PdfPreviewCache(ttl_seconds=0.1)
        cache.put("monthly", b"%PDF-monthly")
        cache.put("annual", b"%PDF-annual")
        cleanup = cache._cleanup_thread
        self.assertIsNotNone(cleanup)
        cleanup.join(timeout=2)
        self.assertFalse(cleanup.is_alive())
        with cache.lock:
            self.assertEqual(cache.entries, {})
            self.assertEqual(cache.size, 0)
        # The next insert starts a cleanup thread again after the idle period.
        cache.put("next", b"%PDF-next")
        next_cleanup = cache._cleanup_thread
        self.assertIsNot(next_cleanup, cleanup)
        next_cleanup.join(timeout=2)
        self.assertFalse(next_cleanup.is_alive())
        with cache.lock:
            self.assertEqual(cache.size, 0)

    def test_concurrent_preview_requests_share_storage_read(self):
        cache = PdfPreviewCache()
        fetching, release = Event(), Event()

        def read_storage():
            fetching.set()
            self.assertTrue(release.wait(5))
            return b"%PDF-shared"

        loader = Mock(side_effect=read_storage)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(cache.load, "document", loader)
            self.assertTrue(fetching.wait(5))
            second = pool.submit(cache.load, "document", loader)
            release.set()
            self.assertEqual(first.result(timeout=5), b"%PDF-shared")
            self.assertEqual(second.result(timeout=5), b"%PDF-shared")
        loader.assert_called_once()

    def test_invalidating_preview_during_storage_read_does_not_restore_stale_bytes(self):
        cache = PdfPreviewCache()
        fetching, release = Event(), Event()

        def read_storage():
            fetching.set()
            self.assertTrue(release.wait(5))
            return b"%PDF-old"

        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(cache.load, "document", read_storage)
            self.assertTrue(fetching.wait(5))
            cache.invalidate("document")
            self.assertEqual(cache.load("document", lambda: b"%PDF-new"), b"%PDF-new")
            release.set()
            self.assertEqual(first.result(timeout=5), b"%PDF-old")
        self.assertEqual(cache.get("document"), b"%PDF-new")

    def test_payslip_previews_reuse_bytes_but_download_and_verification_read_storage(self):
        slip = Mock(payslip_storage_provider="google_drive", payslip_drive_file_id="fixture",
                    payslip_s3_object_key=None, payslip_file_path=None, payslip_name="Payslip")
        pdf = b"%PDF-1.4\nfixture"
        store = Mock()
        store.resolve.return_value = ResolvedPayslipDocument(filename="Payslip.pdf", content=pdf)
        with patch.object(payslip_documents, "preview_cache", PdfPreviewCache()), \
                patch.object(payslip_documents, "get_payslip_document_store", return_value=store) as client:
            self.assertEqual(payslip_documents.serve_payslip_pdf(slip, inline=True).body, pdf)
            self.assertEqual(payslip_documents.serve_payslip_pdf(slip, inline=True).body, pdf)
            self.assertEqual(store.resolve.call_count, 1)
            self.assertEqual(client.call_count, 1)
            self.assertEqual(payslip_documents.serve_payslip_pdf(slip).body, pdf)
            self.assertEqual(store.resolve.call_count, 2)
            store.resolve.side_effect = PayslipDocumentStorageError("PDF missing")
            with self.assertRaises(HTTPException):
                payslip_documents.verify_payslip_document_available(slip)
            self.assertEqual(store.resolve.call_count, 3)

    def test_annual_tax_preview_cache_separates_versions_and_published_bytes(self):
        draft = Mock(tax_computation_code=uuid4())
        pdf = b"%PDF-1.4\ndraft"
        published_pdf = b"%PDF-1.4\npublished"
        store = Mock()
        store.resolve.return_value = ResolvedPayslipDocument(filename="tax.pdf", content=published_pdf)

        def render(computation, employee_name, output_path, *, preview):
            output_path.write_bytes(pdf)

        with patch.object(tax_statement_pdf, "preview_cache", PdfPreviewCache()), \
                patch.object(tax_statement_pdf, "_render_tax_statement", side_effect=render) as renderer, \
                patch.object(tax_statement_pdf, "get_payslip_document_store", return_value=store):
            self.assertEqual(tax_statement_pdf.preview_tax_statement_pdf(computation=draft, employee_name="Employee"), pdf)
            self.assertEqual(tax_statement_pdf.preview_tax_statement_pdf(computation=draft, employee_name="Employee"), pdf)
            self.assertEqual(renderer.call_count, 1)
            draft.tax_computation_code = uuid4()
            tax_statement_pdf.preview_tax_statement_pdf(computation=draft, employee_name="Employee")
            self.assertEqual(renderer.call_count, 2)
            for _ in range(2):
                response = tax_statement_pdf.serve_tax_statement("gdrive:fixture", filename="tax.pdf", preview=True)
                self.assertEqual(response.body, published_pdf)
            self.assertEqual(store.resolve.call_count, 1)
            tax_statement_pdf.serve_tax_statement("gdrive:fixture", filename="tax.pdf")
            self.assertEqual(store.resolve.call_count, 2)

    def test_metadata_worker_parallel_draining_and_single_idle_probe(self):
        async def exercise():
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            barrier = Barrier(3, timeout=5)
            lock = Lock()
            calls = 0
            def deliver():
                nonlocal calls
                with lock:
                    calls += 1
                    index = calls
                if index == 1:
                    return True
                barrier.wait()
                if index == 4:
                    loop.call_soon_threadsafe(stop.set)
                return False
            with patch.object(nucleus_sync, "METADATA_CONCURRENCY", 3), patch.object(nucleus_sync, "_deliver_one", side_effect=deliver):
                await asyncio.wait_for(nucleus_sync.run_publication_sync(stop), 10)
            self.assertEqual(calls, 4)

            stop = asyncio.Event()
            def idle():
                loop.call_soon_threadsafe(stop.set)
                return False
            with patch.object(nucleus_sync, "_deliver_one", side_effect=idle) as probe:
                await asyncio.wait_for(nucleus_sync.run_publication_sync(stop), 5)
            probe.assert_called_once()
        asyncio.run(exercise())

    def test_payment_date_defaults_and_explicit_date(self):
        self.assertEqual(resolve_payment_date("2026-02"), date(2026, 2, 28))
        self.assertEqual(resolve_payment_date("2026-12", date(2026, 12, 28)), date(2026, 12, 28))
        with self.assertRaises(HTTPException):
            resolve_payment_date("2026-12", date(2027, 1, 1))

    def test_new_password_policy_preserves_existing_password_verification(self):
        good = "river-lantern-quartz-84"
        self.assertFalse(password_problems(good))
        self.assertTrue(verify_password(good, hash_password(good)))
        self.assertTrue(password_problems("password1234!"))
        self.assertTrue(password_problems("Exampleuser-123", email="exampleuser@example.test"))
        salt = b"0123456789abcdef"
        digest = hashlib.pbkdf2_hmac("sha256", b"oldpass8", salt, 600000)
        self.assertTrue(verify_password("oldpass8", f"pbkdf2_sha256$600000${salt.hex()}${digest.hex()}"))

    def test_monthly_and_annual_uploads_share_concurrency_limit(self):
        lock = Lock()
        active = 0
        peak = 0

        def upload(path, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                sleep(0.05)
                return StoredPayslipDocument("s3", s3_object_key=kwargs.get("key", str(kwargs.get("payslip_code"))))
            finally:
                with lock:
                    active -= 1

        store = Mock(provider="s3", upload_pdf=upload, upload_from_path=upload)
        with TemporaryDirectory() as directory, ThreadPoolExecutor(max_workers=8) as pool:
            path = Path(directory) / "fixture.pdf"
            path.write_bytes(b"%PDF-1.4\nfixture")
            statement = Mock(tax_year="2026-27", version=1)
            with patch.object(payslip_documents, "generate_payslip_pdf", return_value=str(path)),                     patch.object(payslip_documents, "delete_generated_payslip"):
                jobs = [pool.submit(payslip_documents.generate_and_store_payslip_pdf, snapshot={}, pay_period="2026-12",
                            employee_code=str(i), payslip_code=str(uuid4()), version=1, store=store) for i in range(4)]
                jobs += [pool.submit(store_tax_statement_pdf, computation=statement, employee_code=str(i), local_path=path,
                            store=store) for i in range(4)]
                self.assertEqual(len([job.result() for job in jobs]), 8)
        self.assertLessEqual(peak, UPLOAD_CONCURRENCY)
        self.assertGreaterEqual(peak, min(2, UPLOAD_CONCURRENCY))

    def test_s3_upload_download_and_conflict_recovery(self):
        client = Mock()
        pdf = b"%PDF-1.4\nfixture"
        client.get_object.return_value = {"Body": io.BytesIO(pdf)}
        with patch.dict(os.environ, {"PAYSLIP_S3_BUCKET": "fixture-bucket"}), \
                patch("services.payroll.storage.s3.boto3.client", return_value=client), TemporaryDirectory() as temp:
            store = S3PayslipDocumentStore()
            path = Path(temp) / "test.pdf"
            path.write_bytes(pdf)
            old_id, new_id = str(uuid4()), str(uuid4())
            old = store.upload_from_path(path, year="2026", employee_code="10", pay_period="2026-12", version=1, payslip_code=old_id)
            self.assertTrue(store.exists(old))
            self.assertEqual(store.resolve(old, filename="test.pdf").content, pdf)
            client.put_object.side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
            with self.assertRaises(PayslipDocumentStorageError):
                store.upload_from_path(path, year="2026", employee_code="10", pay_period="2026-12", version=1, payslip_code=old_id)
            client.put_object.side_effect = None
            new = store.upload_from_path(path, year="2026", employee_code="10", pay_period="2026-12", version=1, payslip_code=new_id)
            self.assertNotEqual(old.s3_object_key, new.s3_object_key)
            self.assertEqual(client.put_object.call_args.kwargs["IfNoneMatch"], "*")
            statement = Mock(tax_year="2026-27", version=1)
            tax_ref = store_tax_statement_pdf(computation=statement, employee_code="10", local_path=path, store=store)
            self.assertTrue(tax_ref.startswith("s3:annual-tax-statements/2026-27/10/"))
            store.delete(new)
            client.delete_object.assert_called_once_with(Bucket="fixture-bucket", Key=new.s3_object_key)


@skipUnless(os.getenv("PAYROLL_RUN_DB_TESTS") == "1", "Enable isolated local PostgreSQL tests with PAYROLL_RUN_DB_TESTS=1")
class DatabaseReliabilityTests(TestCase):
    def setUp(self):
        if engine.url.host not in ("localhost", "127.0.0.1", "::1"):
            self.fail("Database tests require a local PostgreSQL server")
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.addCleanup(self.connection.close)
        self.addCleanup(self.transaction.rollback)
        schema = f"payroll_test_{uuid4().hex}"
        self.connection.execute(CreateSchema(schema))
        self.connection.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(self.connection)
        self.sessions = sessionmaker(bind=self.connection, join_transaction_mode="create_savepoint")
        self.db = self.sessions()
        self.addCleanup(self.db.close)
        self.admin = nc_user(user_id=uuid4(), emailID="admin@example.test", firstName="Finance", lastName="Admin", accessLevel=4)
        self.db.add_all([self.admin, PayrollEmployeeSync(id=1)])
        self.db.commit()

    def sync(self, *rows):
        with patch.object(employee_sync, "fetch_employee_directory", return_value=list(rows)):
            return employee_sync.synchronize_employees(self.db, self.admin)

    @staticmethod
    def employee(code="1", active=True, **fields):
        return {"employee_code": code, "employee_name": "Test Employee", "is_active": active,
                "work_email": None, "designation": None, "bank_name": None,
                "account_number": None, "pan_number": None, "uan_number": None, **fields}

    def test_sync_new_unchanged_deactivation_reactivation_and_partial_failure(self):
        self.assertEqual(self.sync(self.employee())["added"], 1)
        count = self.db.scalar(select(func.count()).select_from(nc_payroll_audit_event))
        unchanged = self.sync(self.employee())
        self.assertEqual(unchanged["unchanged"], 1)
        self.assertIsNotNone(unchanged["last_successful_at"])
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payroll_audit_event)), count)
        self.assertEqual(self.sync(self.employee(active=False))["deactivated"], 1)
        self.assertEqual(self.sync(self.employee())["reactivated"], 1)
        success = self.sync(self.employee(designation="Engineer"))
        self.assertEqual(success["updated"], 1)
        partial = self.sync(self.employee(designation=None), self.employee("2", pan_number="invalid"), self.employee("3"))
        self.assertEqual((partial["unchanged"], partial["failed"], partial["added"]), (1, 1, 1))
        self.assertEqual(partial["last_successful_at"], success["last_successful_at"])
        self.assertEqual(self.db.scalar(select(nc_EmployeeDetails).where(nc_EmployeeDetails.employee_code == "1")).designation, "Engineer")
        with patch.object(employee_sync, "fetch_employee_directory", side_effect=NucleusError("Unavailable")):
            with self.assertRaises(HTTPException):
                employee_sync.synchronize_employees(self.db, self.admin)
        stored = self.db.get(PayrollEmployeeSync, 1)
        self.assertEqual(stored.last_successful_at, success["last_successful_at"])
        self.assertEqual(stored.last_result["status"], "failed")

    def test_logout_revokes_old_token(self):
        def claims(version):
            return security.get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=security.issue_staff_token(self.admin.user_id, version)))
        old = claims(0)
        self.assertEqual(security.get_request_user(old, self.db).user_id, self.admin.user_id)
        self.assertEqual(staff_logout(self.db, old)["status"], "success")
        with self.assertRaises(HTTPException) as denied:
            security.get_request_user(old, self.db)
        self.assertEqual(denied.exception.status_code, 401)
        self.assertEqual(security.get_request_user(claims(1), self.db).token_version, 1)

    def create_payslip(self, version=1, previous=None):
        employee = self.db.scalar(select(nc_EmployeeDetails).where(nc_EmployeeDetails.employee_code == "1"))
        if employee is None:
            self.sync(self.employee())
            employee = self.db.scalar(select(nc_EmployeeDetails).where(nc_EmployeeDetails.employee_code == "1"))
        slip = nc_payslip(job_code=employee.user_id, pay_period="2026-12", version=version,
                          payslip_name="December payslip", lifecycle_status="published", created_by=self.admin.user_id,
                          payslip_storage_provider="s3", payslip_s3_object_key=f"payslips/2026/1/PAYSLIP_1_2026-12_v{version}.pdf",
                          supersedes_payslip_code=previous)
        self.db.add(slip)
        self.db.flush()
        nucleus_sync.queue_publication(self.db, slip)
        code = slip.payslip_code
        self.db.commit()
        return code

    def test_published_pdf_recovery_preserves_snapshot_version_and_delivery(self):
        code = self.create_payslip()
        slip = self.db.get(nc_payslip, code)
        original_key = slip.payslip_s3_object_key
        snapshot = {"period": {"payment_date": "2026-12-28"}, "totals": {"net_pay": "50000.00"}}
        slip.calculation_snapshot = snapshot
        slip.payment_date = date(2026, 12, 28)
        delivery = self.db.get(PayslipNucleusSync, code)
        delivery.status = "sent"
        self.db.commit()
        store = Mock()
        store.exists.return_value = False
        with patch.object(document_recovery, "get_payslip_document_store", return_value=store),                 patch.object(document_recovery, "generate_payslip_pdf", return_value="temporary.pdf") as render,                 patch.object(document_recovery, "delete_generated_payslip"):
            result = document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)
            self.assertEqual(result["status"], "recovered")
            self.assertEqual(render.call_args.args[:2], (snapshot, "2026-12"))
            store.upload_pdf.assert_called_once_with("temporary.pdf", key=original_key)
            store.exists.return_value = True
            result = document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)
            self.assertEqual(result["status"], "already_available")
            self.assertEqual(render.call_count, 1)
        slip = self.db.get(nc_payslip, code)
        self.assertEqual((slip.version, slip.lifecycle_status, slip.payslip_s3_object_key), (1, "published", original_key))
        self.assertEqual(slip.calculation_snapshot, snapshot)
        self.assertEqual(self.db.get(PayslipNucleusSync, code).status, "sent")

    def test_local_recovery_restores_original_path(self):
        code = self.create_payslip()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            original = root / "original.pdf"
            rendered = root / "rendered.pdf"
            rendered.write_bytes(b"%PDF-1.4\nfixture")
            slip = self.db.get(nc_payslip, code)
            slip.calculation_snapshot = {"period": {"payment_date": "2026-12-28"}}
            slip.payslip_storage_provider = "local"
            slip.payslip_s3_object_key = None
            slip.payslip_file_path = str(original)
            self.db.commit()
            store = LocalPayslipDocumentStore(root=root)
            with patch.object(document_recovery, "get_payslip_document_store", return_value=store),                     patch.object(document_recovery, "generate_payslip_pdf", return_value=str(rendered)),                     patch.object(document_recovery, "delete_generated_payslip", side_effect=lambda path: Path(path).unlink()):
                result = document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)
                self.assertEqual(result["status"], "recovered")
                self.assertEqual(original.read_bytes(), b"%PDF-1.4\nfixture")
                self.assertFalse(rendered.exists())
                self.assertEqual(document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)["status"], "already_available")

    def test_drive_recovery_preserves_file_id(self):
        code = self.create_payslip()
        slip = self.db.get(nc_payslip, code)
        slip.calculation_snapshot = {"period": {"payment_date": "2026-12-28"}}
        slip.payslip_storage_provider = "google_drive"
        slip.payslip_s3_object_key = None
        slip.payslip_drive_file_id = "original-drive-id"
        self.db.commit()
        store = Mock()
        store.gateway.restore_trashed_pdf.return_value = "restored"
        with patch.object(document_recovery, "get_payslip_document_store", return_value=store):
            self.assertEqual(document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)["status"], "recovered")
            store.gateway.restore_trashed_pdf.assert_called_once_with("original-drive-id")
            store.gateway.restore_trashed_pdf.return_value = "missing"
            with self.assertRaises(HTTPException) as error:
                document_recovery.recover_published_payslip(self.db, payslip_code=code, actor=self.admin)
            self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.db.get(nc_payslip, code).payslip_drive_file_id, "original-drive-id")

    def test_2024_joiner_can_generate_only_current_financial_year(self):
        self.sync(self.employee("1"))
        employee = self.db.scalar(select(nc_EmployeeDetails))
        schema = self.connection.get_execution_options()["schema_translate_map"][None]
        self.connection.execute(text(f'CREATE SEQUENCE "{schema}".compensation_code_seq START WITH 1000'))
        self.connection.execute(text(f"ALTER TABLE {schema}.nc_compensation_details ALTER COLUMN tcode SET DEFAULT nextval('{schema}.compensation_code_seq')"))
        joined = date(2024, 7, 15)
        self.db.add(nc_employee_tax_profile(employee_user_id=employee.user_id, tax_year="2026-27",
            tax_applicable=True, lifecycle_status="approved", created_by=self.admin.user_id, employment_start_date=joined))
        self.db.add(nc_tax_policy_version(tax_year="2026-27", tax_regime="new", version="test", effective_from=date(2026, 4, 1),
            rules={"slabs": [{"up_to": None, "rate": "0.10"}], "standard_deduction": "0"},
            lifecycle_status="active", created_by=self.admin.user_id))
        self.db.commit()
        actor = {"member_id": self.admin.user_id, "token_version": 0}
        request = CreateCompensationVersionRequest(employee_user_id=employee.user_id, effective_from=joined,
            annual_ctc=840000, basic_salary=50000, hra=15000, special_allowance=5000, bonus=0,
            pf_applicable=False, employee_pf=0, employer_pf=0, professional_tax=0)
        result = createCompensationVersion(request, actor, self.db)
        self.assertEqual(result.compensation.effective_from, joined)
        self.assertEqual([p.tax_year for p in self.db.scalars(select(nc_employee_tax_profile))], ["2026-27"])
        computation = self.db.scalar(select(nc_annual_tax_computation))
        self.assertEqual(computation.tax_year, "2026-27")
        self.assertEqual(computation.projected_annual_income, Decimal("840000.00"))
        self.assertEqual(computation.calculation_snapshot["tds_application_start_period"], "2026-04")
        from endpoints.payroll.tax import review_annual_tax, publish_annual_tax
        from schemas.payroll.tax import TaxComputationActionRequest
        tax_request = TaxComputationActionRequest(tax_computation_code=computation.tax_computation_code)
        self.assertEqual(review_annual_tax(tax_request, actor, self.db).computation.lifecycle_status, "reviewed")
        with patch("endpoints.payroll.tax.generate_tax_statement_pdf", return_value="s3:fixture-tax.pdf"):
            self.assertEqual(publish_annual_tax(tax_request, actor, self.db).computation.lifecycle_status, "published")
        for period in ("2026-04", "2026-11"):
            ready, skipped, _, tds = calculation.resolve_payroll_readiness(self.db, employees=[employee], pay_period=period)
            self.assertEqual(len(ready), 1)
            self.assertFalse(skipped)
            self.assertEqual(tds[employee.user_id], Decimal("7000.00") if period == "2026-04" else Decimal("16800.00"))
        run = nc_payroll_run(pay_period="2026-04", created_by=self.admin.user_id)
        self.db.add(run); self.db.commit()
        with patch.object(calculation, "generate_and_store_payslip_pdf", return_value=StoredPayslipDocument("s3", s3_object_key="april-fixture.pdf")):
            result = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin,
                calculation_request=CalculatePayrollRunRequest(payroll_run_code=run.payroll_run_code))
        self.assertEqual(result.generated_payslip_count, 1)
        self.assertEqual(self.db.scalar(select(nc_payslip)).gross_earnings, Decimal("70000.00"))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_tax_policy_version)), 1)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_employee_tax_profile)), 1)

    def test_backfill_salary_and_tax_before_published_december(self):
        self.sync(self.employee("1"))
        employee = self.db.scalar(select(nc_EmployeeDetails))
        schema = self.connection.get_execution_options()["schema_translate_map"][None]
        self.connection.execute(text(f'CREATE SEQUENCE "{schema}".compensation_code_seq START WITH 1000'))
        self.connection.execute(text(f"ALTER TABLE {schema}.nc_compensation_details ALTER COLUMN tcode SET DEFAULT nextval('{schema}.compensation_code_seq')"))
        profile = nc_employee_tax_profile(employee_user_id=employee.user_id, tax_year="2026-27", tax_applicable=True,
            lifecycle_status="approved", created_by=self.admin.user_id, employment_start_date=date(2026, 10, 1))
        policy = nc_tax_policy_version(tax_year="2026-27", tax_regime="new", version="test", effective_from=date(2026, 4, 1),
            rules={"slabs": [{"up_to": None, "rate": "0.10"}], "standard_deduction": "0"},
            lifecycle_status="active", created_by=self.admin.user_id)
        dec_salary = nc_CompensationDetails(tcode=1, job_code=employee.job_code, basic_salary=50000, hra=15000,
            special_allowance=5000, bonus=0, annual_ctc=1000000, pf_applicable=False, effective_from=date(2026, 12, 1))
        self.db.add_all([profile, policy, dec_salary]); self.db.flush()
        original_tax = create_salary_only_tax_draft(self.db, employee=employee, tax_year="2026-27", as_of_period="2026-12",
            actor_user_id=self.admin.user_id, trigger="manual")
        original_tax.lifecycle_status = "published"
        december = nc_payslip(job_code=employee.user_id, pay_period="2026-12", version=1,
            lifecycle_status="published", compensation_code=dec_salary.tid, gross_earnings=70000,
            total_deductions=12000, net_pay=58000, created_by=self.admin.user_id)
        self.db.add(december); self.db.flush()
        self.db.add(nc_payslip_line(payslip_code=december.payslip_code, line_type="deduction", line_key="tds",
            display_label="TDS", amount=12000, display_order=1, source="annual_tax_computation"))
        self.db.commit()
        request = CreateCompensationVersionRequest(employee_user_id=employee.user_id, effective_from=date(2026, 11, 1),
            annual_ctc=1000000, basic_salary=50000, hra=15000, special_allowance=5000, bonus=0,
            pf_applicable=False, employee_pf=0, employer_pf=0, professional_tax=0)
        actor = {"member_id": self.admin.user_id, "token_version": 0}
        response = createCompensationVersion(request, actor, self.db)
        self.assertEqual(response.compensation.effective_to, date(2026, 11, 30))
        self.assertEqual(dec_salary.effective_from, date(2026, 12, 1))
        self.assertIsNone(dec_salary.effective_to)
        self.assertEqual(december.compensation_code, dec_salary.tid)
        self.assertEqual(december.lifecycle_status, "published")
        revised = self.db.scalar(select(nc_annual_tax_computation).where(nc_annual_tax_computation.employee_user_id == employee.user_id).order_by(nc_annual_tax_computation.version.desc()))
        self.assertEqual(revised.calculation_snapshot["tds_application_start_period"], "2026-11")
        self.assertEqual(revised.projected_annual_income, Decimal("350000.00"))
        self.assertEqual(revised.tds_deducted_ytd, Decimal("12000.00"))
        ready, skipped, *_ = calculation.resolve_payroll_readiness(self.db, employees=[employee], pay_period="2026-11")
        self.assertFalse(ready)
        self.assertEqual(skipped[0]["status"], "tax_statement_required")
        revised.lifecycle_status = "published"; self.db.commit()
        ready, skipped, _, tds = calculation.resolve_payroll_readiness(self.db, employees=[employee], pay_period="2026-11")
        self.assertEqual(len(ready), 1)
        self.assertFalse(skipped)
        self.assertEqual(tds[employee.user_id], Decimal("5750.00"))
        # Older published calculations included historical forecast earnings
        # but recorded the calculation month as their application start.
        revised.calculation_snapshot = {**revised.calculation_snapshot, "tds_application_start_period": "2026-12"}
        self.db.commit()
        legacy_ready, legacy_skipped, _, legacy_tds = calculation.resolve_payroll_readiness(
            self.db, employees=[employee], pay_period="2026-11")
        self.assertEqual(len(legacy_ready), 1)
        self.assertFalse(legacy_skipped)
        self.assertEqual(legacy_tds[employee.user_id], Decimal("5750.00"))
        november_run = nc_payroll_run(pay_period="2026-11", created_by=self.admin.user_id)
        self.db.add(november_run)
        self.db.commit()
        with patch.object(calculation, "generate_and_store_payslip_pdf", return_value=StoredPayslipDocument("s3", s3_object_key="november-fixture.pdf")):
            generated = calculation.calculate_payroll_run(self.db, payroll_run=november_run, payroll_admin=self.admin,
                calculation_request=CalculatePayrollRunRequest(payroll_run_code=november_run.payroll_run_code))
        self.assertEqual(generated.generated_payslip_count, 1)
        november = self.db.scalar(select(nc_payslip).where(nc_payslip.job_code == employee.user_id, nc_payslip.pay_period == "2026-11"))
        self.assertEqual(november.lifecycle_status, "draft")
        self.assertEqual(november.total_deductions, Decimal("5750.00"))
        self.assertEqual(december.lifecycle_status, "published")

    def test_parallel_monthly_generation_preserves_successful_drafts_and_retries_failure(self):
        self.sync(self.employee("1"), self.employee("2"))
        employees = self.db.scalars(select(nc_EmployeeDetails)).all()
        for employee in employees:
            self.db.add(nc_CompensationDetails(tcode=int(employee.employee_code), job_code=employee.job_code,
                basic_salary=50000, effective_from=date(2026, 4, 1), pf_applicable=False))
            self.db.add(nc_employee_tax_profile(employee_user_id=employee.user_id, tax_year="2026-27",
                tax_applicable=False, lifecycle_status="approved", created_by=self.admin.user_id,
                employment_start_date=date(2026, 4, 1)))
        run = nc_payroll_run(pay_period="2026-12", created_by=self.admin.user_id)
        self.db.add(run)
        self.db.commit()
        request = CalculatePayrollRunRequest(payroll_run_code=run.payroll_run_code)
        with patch.object(calculation, "generate_and_store_payslip_pdf",
                          side_effect=PayslipDocumentStorageError("Storage unavailable")):
            all_failed = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
            self.assertEqual(all_failed.generated_payslip_count, 0)
            self.assertEqual(len(all_failed.failed_employees), 2)
            self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 0)
        barrier = Barrier(2, timeout=10)
        stored = StoredPayslipDocument("s3", s3_object_key="fixture-one.pdf")

        def generate(**job):
            barrier.wait()
            if job["employee_code"] == "2":
                raise PayslipDocumentStorageError("Simulated upload failure")
            return stored

        with patch.object(calculation, "generate_and_store_payslip_pdf", side_effect=generate), \
                patch.object(calculation, "delete_stored_payslip_document") as cleanup:
            first_result = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
            self.assertEqual(first_result.generated_payslip_count, 1)
            self.assertEqual(len(first_result.failed_employees), 1)
            cleanup.assert_not_called()
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 1)
        first = self.db.scalar(select(nc_payslip))
        self.assertEqual(first.payslip_s3_object_key, "fixture-one.pdf")
        first_code = first.payslip_code

        # Simulate a failed commit after the remaining PDF was uploaded.
        failed_ref = StoredPayslipDocument("s3", s3_object_key="failed-commit.pdf")
        commit = self.db.commit
        calls = 0
        def fail_draft_commit():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise SQLAlchemyError("Simulated database commit failure")
            return commit()
        with patch.object(calculation, "generate_and_store_payslip_pdf", return_value=failed_ref), \
                patch.object(self.db, "commit", side_effect=fail_draft_commit), \
                patch.object(calculation, "delete_stored_payslip_document") as cleanup:
            failed_commit = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
            self.assertEqual(failed_commit.generated_payslip_count, 0)
            self.assertEqual(len(failed_commit.failed_employees), 1)
            cleanup.assert_called_once_with(failed_ref)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 1)

        with patch.object(calculation, "generate_and_store_payslip_pdf",
                          return_value=StoredPayslipDocument("s3", s3_object_key="fixture-two.pdf")) as retry, \
                self.assertLogs("uvicorn.error.payroll.timing", level="INFO") as timing_logs:
            result = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
        self.assertEqual(result.generated_payslip_count, 1)
        self.assertEqual(result.failed_employees, [])
        self.assertEqual(retry.call_count, 1)
        self.assertEqual(retry.call_args.kwargs["employee_code"], "2")
        self.assertTrue(any("operation=monthly_generation_batch" in entry and "generated=1" in entry
                            and "duration_ms=" in entry for entry in timing_logs.output))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 2)
        self.assertEqual(self.db.get(nc_payslip, first_code).payslip_s3_object_key, "fixture-one.pdf")

        source = self.db.get(nc_payslip, first_code)
        source.lifecycle_status = "published"
        source.published_by = self.admin.user_id
        source.published_at = datetime.now(timezone.utc)
        self.db.commit()
        correction = CalculatePayrollRunRequest(payroll_run_code=run.payroll_run_code, employee_user_ids=[source.job_code])
        with patch.object(calculation, "generate_and_store_payslip_pdf", side_effect=PayslipDocumentStorageError("Upload failed")):
            failed_correction = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin,
                calculation_request=correction, replacement=source, correction_reason="Correct monthly input")
        self.assertEqual(failed_correction.generated_payslip_count, 0)
        self.assertEqual(self.db.get(nc_payslip, first_code).lifecycle_status, "published")
        with patch.object(calculation, "generate_and_store_payslip_pdf",
                          return_value=StoredPayslipDocument("s3", s3_object_key="corrected.pdf")):
            corrected = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin,
                calculation_request=correction, replacement=source, correction_reason="Correct monthly input")
        self.assertEqual(corrected.generated_payslip_count, 1)
        replacement = self.db.scalar(select(nc_payslip).where(nc_payslip.supersedes_payslip_code == first_code))
        self.assertEqual(replacement.version, 2)
        self.assertEqual(replacement.lifecycle_status, "draft")
        self.assertEqual(self.db.get(nc_payslip, first_code).payslip_s3_object_key, "fixture-one.pdf")
        self.assertEqual(self.db.get(nc_payslip, first_code).lifecycle_status, "published")

    def test_queued_job_commits_before_other_employee_finishes_and_retries_failure(self):
        # Use a committed, isolated test schema to verify visibility across DB sessions.
        schema = f"payroll_generation_test_{uuid4().hex}"
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        def drop_schema():
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
        self.addCleanup(drop_schema)
        isolated = engine.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(isolated)
        sessions = sessionmaker(bind=isolated)
        actor_id = uuid4()
        with sessions.begin() as db:
            admin = nc_user(user_id=actor_id, emailID="queue-admin@example.test", firstName="Finance", lastName="Admin", accessLevel=4)
            db.add_all([admin, PayrollEmployeeSync(id=1)])
        with sessions() as db:
            admin = db.get(nc_user, actor_id)
            with patch.object(employee_sync, "fetch_employee_directory", return_value=[self.employee("1"), self.employee("2")]):
                employee_sync.synchronize_employees(db, admin)
            employees = db.scalars(select(nc_EmployeeDetails)).all()
            ids = {employee.employee_code: employee.user_id for employee in employees}
            for employee in employees:
                db.add(nc_CompensationDetails(tcode=int(employee.employee_code), job_code=employee.job_code,
                    basic_salary=50000, effective_from=date(2026, 4, 1), pf_applicable=False))
                db.add(nc_employee_tax_profile(employee_user_id=employee.user_id, tax_year="2026-27",
                    tax_applicable=False, lifecycle_status="approved", created_by=actor_id,
                    employment_start_date=date(2026,4,1)))
            db.commit()
            queued = generation_jobs.enqueue_generation(db, actor=admin, pay_period="2026-12",
                payment_date=date(2026,12,28), employee_user_ids=list(ids.values()))
            self.assertEqual(queued["status"], "queued")
            with self.assertRaises(HTTPException) as duplicate:
                generation_jobs.enqueue_generation(db, actor=admin, pay_period="2026-12",
                    payment_date=date(2026,12,28), employee_user_ids=list(ids.values()))
            self.assertEqual(duplicate.exception.status_code, 409)

        release = Event()
        def generate(**job):
            if job["employee_code"] == "2":
                if not release.wait(10):
                    raise RuntimeError("Test did not observe the first committed draft")
                raise PayslipDocumentStorageError("Simulated connection failure")
            return StoredPayslipDocument("s3", s3_object_key="first.pdf")

        with patch.object(generation_jobs, "SessionLocal", sessions), \
                patch.object(calculation, "generate_and_store_payslip_pdf", side_effect=generate), \
                ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(generation_jobs.process_generation_job)
            try:
                first_code = None
                for _ in range(100):
                    with sessions() as observer:
                        first = observer.scalar(select(nc_payslip).where(nc_payslip.job_code == ids["1"]))
                        if first is not None:
                            # Read progress after observing the commit; a poll
                            # made before it may legitimately show zero drafts.
                            progress = generation_jobs.latest_generation_job(observer, "2026-12")
                            first_code = first.payslip_code
                            self.assertEqual(progress["status"], "queued")
                            self.assertTrue(generation_in_progress(observer, first.payroll_run_code))
                            with self.assertRaises(HTTPException) as overlap:
                                with protect_generation(observer, first.payroll_run_code):
                                    self.fail("An overlapping generation acquired the same run lock")
                            self.assertEqual(overlap.exception.status_code, 409)
                            # A competing background worker cannot claim the queued
                            # job while the first worker owns its session lock.
                            self.assertFalse(generation_jobs.process_generation_job())
                            self.assertEqual(progress["generated_employee_ids"], [str(ids["1"])])
                            break
                    if future.done():
                        break
                    sleep(0.05)
                self.assertIsNotNone(first_code, "First payslip should be visible while the second generates")
            finally:
                release.set()
            self.assertTrue(future.result(timeout=10))
        with sessions() as db:
            progress = generation_jobs.latest_generation_job(db, "2026-12")
            self.assertEqual(progress["status"], "failed")
            self.assertEqual(progress["employee_user_ids"], [str(ids["2"])])
            self.assertEqual(progress["result"], {"failed_employees": [{"employee_user_id": str(ids["2"]), "reason": "Simulated connection failure"}]})
            self.assertEqual(progress["payment_date"], "2026-12-28")
            self.assertEqual(db.scalar(select(func.count()).select_from(PayrollGenerationJob)), 1)
            admin = db.get(nc_user, actor_id)
            generation_jobs.enqueue_generation(db, actor=admin, pay_period="2026-12",
                payment_date=date(2026,12,28), employee_user_ids=[ids["2"]])
        with patch.object(generation_jobs, "SessionLocal", sessions), \
                patch.object(calculation, "generate_and_store_payslip_pdf",
                    return_value=StoredPayslipDocument("s3", s3_object_key="second.pdf")) as retry:
            self.assertTrue(generation_jobs.process_generation_job())
            self.assertEqual(retry.call_count, 1)
            self.assertEqual(retry.call_args.kwargs["employee_code"], "2")
        with sessions() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(nc_payslip)), 2)
            self.assertEqual(db.get(nc_payslip, first_code).payslip_s3_object_key, "first.pdf")
            self.assertEqual(db.get(nc_payslip, first_code).payment_date, date(2026,12,28))
            self.assertIsNone(generation_jobs.latest_generation_job(db, "2026-12"))
            self.assertEqual(db.scalar(select(func.count()).select_from(PayrollGenerationJob)), 0)
            self.assertEqual(db.scalar(select(func.count()).select_from(nc_payroll_audit_event).where(
                nc_payroll_audit_event.action == "payroll_run_calculated")), 2)

            # A worker can resume a queued request when a prior attempt already
            # committed one employee before it stopped.
            generation_jobs.enqueue_generation(db, actor=db.get(nc_user, actor_id), pay_period="2026-11",
                payment_date=date(2026,11,28), employee_user_ids=list(ids.values()))
            with patch.object(calculation, "generate_and_store_payslip_pdf",
                              return_value=StoredPayslipDocument("s3", s3_object_key="interrupted-first.pdf")):
                generation_jobs.generate_for_period(db, actor=db.get(nc_user, actor_id), pay_period="2026-11",
                    payment_date=date(2026,11,28), employee_user_ids=[ids["1"]])
        with patch.object(generation_jobs, "SessionLocal", sessions), \
                patch.object(calculation, "generate_and_store_payslip_pdf",
                    return_value=StoredPayslipDocument("s3", s3_object_key="resumed-second.pdf")) as resumed:
            self.assertTrue(generation_jobs.process_generation_job())
            self.assertEqual(resumed.call_count, 1)
            self.assertEqual(resumed.call_args.kwargs["employee_code"], "2")
        with sessions() as db:
            self.assertIsNone(generation_jobs.latest_generation_job(db, "2026-11"))
            self.assertEqual(db.scalar(select(func.count()).select_from(nc_payslip).where(nc_payslip.pay_period == "2026-11")), 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(PayrollGenerationJob)), 0)

    def test_generation_job_cleanup_keeps_latest_unresolved_failures_and_active_requests(self):
        first, second, third, pending = [str(uuid4()) for _ in range(4)]
        now = datetime.now(timezone.utc)
        def job(employee_ids, status, result, created_at):
            return PayrollGenerationJob(pay_period="2026-12", payment_date=date(2026,12,28),
                employee_user_ids=employee_ids, requested_by=self.admin.user_id, status=status,
                result=result, created_at=created_at)

        old_failure = job([first, second], "completed", {"failed_employees": [
            {"employee_user_id": first, "reason": "Previous failure"},
            {"employee_user_id": second, "reason": "Still needs retry"}]}, now)
        latest_failure = job([first], "failed", {"error": "Latest failure"}, now + timedelta(seconds=1))
        success = job([third], "completed", {"generated_payslip_count": 1, "failed_employees": []}, now)
        active = job([pending], "queued", None, now)
        self.db.add_all([old_failure, latest_failure, success, active])
        self.db.commit()
        success_id, active_id = success.id, active.id
        self.assertEqual(prune_finished_generation_jobs(self.db, "2026-12"), 1)
        self.db.commit()
        self.assertIsNone(self.db.get(PayrollGenerationJob, success_id))
        self.assertEqual(self.db.get(PayrollGenerationJob, active_id).employee_user_ids, [pending])
        self.assertEqual(old_failure.employee_user_ids, [second])
        self.assertEqual(latest_failure.result, {"failed_employees": [{"employee_user_id": first, "reason": "Latest failure"}]})
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PayrollGenerationJob)), 3)

    def test_publication_verifies_documents_in_parallel_and_preserves_atomicity(self):
        if UPLOAD_CONCURRENCY < 2:
            self.skipTest("Parallel publication requires at least two storage slots")
        self.sync(self.employee("1"), self.employee("2"))
        run = nc_payroll_run(pay_period="2026-12", created_by=self.admin.user_id)
        self.db.add(run)
        self.db.flush()
        slips = []
        for employee in self.db.scalars(select(nc_EmployeeDetails)).all():
            slip = nc_payslip(job_code=employee.user_id, pay_period=run.pay_period, payroll_run_code=run.payroll_run_code,
                version=1, payslip_name="December payslip", lifecycle_status="reviewed", created_by=self.admin.user_id,
                payslip_storage_provider="s3", payslip_s3_object_key=f"test-{employee.employee_code}.pdf")
            self.db.add(slip)
            slips.append(slip)
        self.db.commit()
        codes = [slip.payslip_code for slip in slips]
        def store_fixture(fail):
            barrier = Barrier(2, timeout=5)
            def resolve(ref, *, filename):
                barrier.wait()
                if fail and ref.s3_object_key == "test-2.pdf":
                    raise PayslipDocumentStorageError("PDF is unavailable")
                return ResolvedPayslipDocument(filename=filename, content=b"%PDF-fixture")
            return Mock(resolve=resolve)
        with patch.object(payslip_documents, "get_payslip_document_store", return_value=store_fixture(True)):
            with self.assertRaises(HTTPException) as failure:
                workflow.publish_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, payslip_codes=set(codes))
            self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PayslipNucleusSync)), 0)
        self.assertTrue(all(self.db.get(nc_payslip, code).lifecycle_status == "reviewed" for code in codes))
        with patch.object(payslip_documents, "get_payslip_document_store", return_value=store_fixture(False)):
            published, _ = workflow.publish_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, payslip_codes=set(codes))
        self.assertEqual(len(published), 2)
        self.assertTrue(all(self.db.get(nc_payslip, code).lifecycle_status == "published" for code in codes))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PayslipNucleusSync).where(PayslipNucleusSync.status == "pending")), 2)

    def test_independent_metadata_deliveries_overlap_and_corrections_follow_receipt(self):
        schema = f"payroll_delivery_test_{uuid4().hex}"
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        def drop_schema():
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
        self.addCleanup(drop_schema)
        isolated = engine.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(isolated)
        sessions = sessionmaker(bind=isolated)
        actor_id = uuid4()
        with sessions.begin() as db:
            db.add_all([nc_user(user_id=actor_id, emailID="delivery-admin@example.test", firstName="Finance",
                lastName="Admin", accessLevel=4), PayrollEmployeeSync(id=1)])
        with sessions() as db:
            actor = db.get(nc_user, actor_id)
            with patch.object(employee_sync, "fetch_employee_directory", return_value=[self.employee("1"), self.employee("2")]):
                employee_sync.synchronize_employees(db, actor)
            employees = {employee.employee_code: employee for employee in db.scalars(select(nc_EmployeeDetails)).all()}
            def add_slip(employee, version, predecessor=None):
                slip = nc_payslip(job_code=employee.user_id, pay_period="2026-12", version=version,
                    payslip_name="December payslip", lifecycle_status="published", created_by=actor_id,
                    payslip_storage_provider="s3", payslip_s3_object_key=f"{employee.employee_code}-{version}.pdf",
                    supersedes_payslip_code=predecessor)
                db.add(slip)
                db.flush()
                nucleus_sync.queue_publication(db, slip)
                db.flush()
                return slip.payslip_code
            first = add_slip(employees["1"], 1)
            second = add_slip(employees["2"], 1)
            correction = add_slip(employees["1"], 2, first)
            due = datetime.now(timezone.utc) - timedelta(seconds=5)
            for code in (first, second):
                db.get(PayslipNucleusSync, code).next_attempt_at = due
            db.get(PayslipNucleusSync, correction).next_attempt_at = due + timedelta(seconds=1)
            db.commit()

        first_receipt, correction_receipt = uuid4(), uuid4()
        barrier = Barrier(2, timeout=5)
        calls = []
        def submit(path, body):
            row, = body["payslips"]
            calls.append((body["idempotency_key"], dict(row)))
            if row["version"] == 1:
                barrier.wait()
                if row["employee_code"] == "2":
                    return {"rows": [{"status": "rejected", "error_code": "duplicate_version"}]}
                return {"rows": [{"status": "accepted", "payslip_code": str(first_receipt)}]}
            self.assertEqual(row["supersedes_payslip_code"], str(first_receipt))
            return {"rows": [{"status": "accepted", "payslip_code": str(correction_receipt)}]}

        with patch.object(nucleus_sync, "SessionLocal", sessions), patch.object(nucleus_sync, "nucleus_request", side_effect=submit):
            with sessions.begin() as db:
                db.get(PayslipNucleusSync, correction).next_attempt_at = due - timedelta(seconds=1)
            self.assertTrue(nucleus_sync._deliver_one())
            self.assertEqual(calls, [])
            with sessions.begin() as db:
                deferred = db.get(PayslipNucleusSync, correction)
                self.assertEqual((deferred.status, deferred.attempts), ("pending", 0))
                deferred.next_attempt_at = due + timedelta(seconds=1)
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertTrue(all(future.result(timeout=10) for future in [pool.submit(nucleus_sync._deliver_one), pool.submit(nucleus_sync._deliver_one)]))
            self.assertTrue(nucleus_sync._deliver_one())
            self.assertFalse(nucleus_sync._deliver_one())
        with sessions() as db:
            self.assertEqual(db.get(PayslipNucleusSync, first).nucleus_payslip_code, first_receipt)
            failed = db.get(PayslipNucleusSync, second)
            self.assertEqual(failed.status, "failed")
            self.assertIn("duplicate_version", failed.last_error)
            self.assertEqual(db.get(PayslipNucleusSync, correction).nucleus_payslip_code, correction_receipt)
        self.assertEqual(len({key for key, _ in calls}), 3)

    def test_delivery_retry_uses_stable_key_for_timeouts_and_fresh_key_for_rejection(self):
        code = self.create_payslip()
        keys = []
        receipt = str(uuid4())
        outcomes = iter([NucleusError("Timeout"), {"rows": [{"status": "rejected", "error_code": "invalid_employee"}]},
                         {"rows": [{"status": "accepted", "payslip_code": receipt}]}])

        def submit(path, body):
            keys.append(body["idempotency_key"])
            result = next(outcomes)
            if isinstance(result, Exception):
                raise result
            return result

        with patch.object(nucleus_sync, "SessionLocal", self.sessions), patch.object(nucleus_sync, "nucleus_request", side_effect=submit):
            self.assertTrue(nucleus_sync._deliver_one())
            pending = self.db.get(PayslipNucleusSync, code)
            self.assertEqual(pending.status, "pending")
            self.assertIsNotNone(pending.last_attempt_at)
            pending.next_attempt_at = datetime.now(timezone.utc)
            self.db.commit()
            self.assertTrue(nucleus_sync._deliver_one())
            self.assertEqual(self.db.get(PayslipNucleusSync, code).status, "failed")
            self.assertEqual(nucleus_sync.retry_failed_delivery(self.db, payslip_code=code, actor=self.admin)["status"], "pending")
            self.assertEqual(nucleus_sync.retry_failed_delivery(self.db, payslip_code=code, actor=self.admin)["status"], "pending")
            self.db.commit()
            self.assertTrue(nucleus_sync._deliver_one())
            sent = self.db.get(PayslipNucleusSync, code)
            self.assertEqual((sent.status, sent.attempts), ("sent", 3))
            self.assertIsNotNone(sent.sent_at)
            self.assertEqual(keys[0], keys[1])
            self.assertNotEqual(keys[1], keys[2])
            with self.assertRaises(HTTPException):
                nucleus_sync.retry_failed_delivery(self.db, payslip_code=code, actor=self.admin)

    def test_reconciliation_retries_failed_deletes_and_keeps_all_published_versions(self):
        first = self.create_payslip()
        second = self.create_payslip(version=2, previous=first)
        employee = self.db.scalar(select(nc_EmployeeDetails).where(nc_EmployeeDetails.employee_code == "1"))
        policy = nc_tax_policy_version(tax_year="2026-27", tax_regime="new", version="v1", effective_from=date(2026, 4, 1), rules={}, created_by=self.admin.user_id)
        profile = nc_employee_tax_profile(employee_user_id=employee.user_id, tax_year="2026-27", created_by=self.admin.user_id)
        self.db.add_all([policy, profile]); self.db.flush()
        annual = nc_annual_tax_computation(employee_user_id=employee.user_id, tax_profile_code=profile.tax_profile_code,
            tax_policy_code=policy.tax_policy_code, tax_year="2026-27", projected_annual_income=0, taxable_income=0,
            projected_annual_tax=0, tds_deducted_ytd=0, remaining_tds=0, recommended_monthly_tds=0,
            calculation_snapshot={}, created_by=self.admin.user_id, lifecycle_status="published",
            statement_file_path="s3:annual-tax-statements/2026-27/1/TAX_STATEMENT_1_2026-27_v1.pdf")
        self.db.add(annual); self.db.commit()
        protected = reconciliation.referenced_documents(self.db)
        self.assertEqual(len(protected), 3)
        self.db.commit()
        orphan_month = StoredPayslipDocument("s3", s3_object_key="payslips/2026/1/PAYSLIP_1_2026-12_v3.pdf")
        orphan_tax = StoredPayslipDocument("s3", s3_object_key="annual-tax-statements/2026-27/1/TAX_STATEMENT_1_2026-27_v2.pdf")
        store = Mock(); store.delete.side_effect = ConnectionError("temporary storage failure")
        with patch.object(reconciliation, "SessionLocal", self.sessions):
            self.assertEqual(reconciliation.reconcile_store(store, protected | {orphan_month, orphan_tax}), 0)
            store.delete.reset_mock(); store.delete.side_effect = None
            self.assertEqual(reconciliation.reconcile_store(store, protected | {orphan_month, orphan_tax}), 2)
        self.assertEqual({call.args[0] for call in store.delete.call_args_list}, {orphan_month, orphan_tax})
        self.assertIsNotNone(self.db.get(nc_payslip, first))
        self.assertIsNotNone(self.db.get(nc_payslip, second))
