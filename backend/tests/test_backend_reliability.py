import hashlib
import io
import os
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from concurrent.futures import ThreadPoolExecutor
from time import sleep
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.schema import CreateSchema
from sqlalchemy.orm import sessionmaker

import main  # Register ORM models.
import security
from database import Base, engine
from endpoints.standalone import staff_logout
from models.employeeDetails import nc_EmployeeDetails
from models.compensationDetails import nc_CompensationDetails
from models.payroll.runs import nc_payroll_run
from schemas.payroll.runs import CalculatePayrollRunRequest
from models.payroll.audit import nc_payroll_audit_event
from models.payroll.nucleus_sync import PayslipNucleusSync
from models.payroll.payslips import nc_payslip
from models.payroll.settings import PayrollEmployeeSync
from models.payroll.tax import nc_annual_tax_computation, nc_employee_tax_profile, nc_tax_policy_version
from models.user import nc_user
from services.nucleus import NucleusError
from services.password_auth import hash_password, verify_password
from services.password_policy import password_problems
from services.payroll import calculation, document_recovery, employee_sync, nucleus_sync, payslip_documents
from services.payroll.document_pipeline import UPLOAD_CONCURRENCY
from services.payroll.calculation import resolve_payment_date
from services.payroll.storage import reconciliation
from services.payroll.storage.s3 import S3PayslipDocumentStore
from services.payroll.storage.local import LocalPayslipDocumentStore
from services.payroll.storage.types import StoredPayslipDocument, PayslipDocumentStorageError
from services.payroll.tax_statement_pdf import store_tax_statement_pdf


class SecurityAndStorageTests(TestCase):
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

    def test_parallel_monthly_generation_waits_for_all_uploads_before_rollback(self):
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
        barrier = Barrier(2, timeout=10)
        stored = StoredPayslipDocument("s3", s3_object_key="fixture-one.pdf")

        def generate(**job):
            barrier.wait()
            if job["employee_code"] == "2":
                raise PayslipDocumentStorageError("Simulated upload failure")
            return stored

        with patch.object(calculation, "generate_and_store_payslip_pdf", side_effect=generate),                 patch.object(calculation, "delete_stored_payslip_document") as cleanup:
            with self.assertRaises(HTTPException) as failure:
                calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
            self.assertEqual(failure.exception.status_code, 503)
            cleanup.assert_called_once_with(stored)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 0)

        def succeed(**job):
            return StoredPayslipDocument("s3", s3_object_key=f"fixture-{job['employee_code']}.pdf")

        with patch.object(calculation, "generate_and_store_payslip_pdf", side_effect=succeed):
            result = calculation.calculate_payroll_run(self.db, payroll_run=run, payroll_admin=self.admin, calculation_request=request)
        self.assertEqual(result.generated_payslip_count, 2)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(nc_payslip)), 2)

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
