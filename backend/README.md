# Bespoke Payroll Backend

FastAPI service for employee compensation, annual tax, monthly payslips, review, publication, corrections and audit history. Payroll uses PostgreSQL for application records and private document storage for PDFs. Nucleus supplies employee information and delivers published payslips to employees using private document references.

## Local setup (Windows)

Install Python 3.12, Git and Docker Desktop with Docker Compose. Run the following commands from the repository root.

### 1. Configure PostgreSQL

Copy the environment templates once, then edit the local files.

```powershell
Copy-Item .env.example .env
Copy-Item backend/.env.example backend/.env
```

The root `.env` configures Docker Compose. Choose a local PostgreSQL password and use the same credentials in backend `DATABASE_URL`. The example maps local port 5433 to PostgreSQL port 5432 inside the container. Update both `POSTGRES_PORT` and `DATABASE_URL` if changing the local port. The local environment files are ignored by Git.

```powershell
docker compose up -d --wait postgres
docker compose ps
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT current_database();"'
```

Docker initializes the database and user on the first start with an empty volume. Alembic creates the application tables. The named volume retains data across restarts.

### 2. Install dependencies

```powershell
py -3.12 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m pip check
```

### 3. Configure the backend

Use [.env.example](.env.example) as the list of backend settings. In particular:

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | Payroll PostgreSQL database |
| `PAYROLL_JWT_SECRET` | Staff token signing secret (at least 32 bytes) |
| `PAYROLL_DATA_ENCRYPTION_KEY` | Separate Fernet key for employee account, PAN and UAN encryption |
| `NUCLEUS_API_BASE_URL` | Nucleus backend origin, without `/api/1.0` |
| `NUCLEUS_PAYROLL_INTEGRATION_KEY` | Nucleus integration credential with `payroll.employees.read` and `payroll.payslips.write` |
| `GOOGLE_OAUTH_CLIENT_IDS` | Payroll Google OAuth web client ID |
| `GOOGLE_OAUTH_ALLOWED_DOMAINS` | Optional allowed Google Workspace domains |
| `PAYSLIP_STORAGE_PROVIDER` | `local`, `google_drive` or `s3` |
| `PAYSLIP_STORAGE_ROOT` | Local private storage and PDF rendering directory |
| `PAYSLIP_CHROME_EXECUTABLE` | Optional Chrome executable for PDF rendering |
| `PAYROLL_PDF_CONCURRENCY` | Maximum concurrent PDF renders per process (default 4) |
| `PAYROLL_UPLOAD_CONCURRENCY` | Maximum concurrent uploads and fresh publication PDF checks per process (default 8) |
| `PAYROLL_METADATA_CONCURRENCY` | Maximum concurrent independent Nucleus deliveries per process (default 4, range 1–8) |
| `PAYROLL_RUN_BACKGROUND_WORKERS` | Enable background tasks in the API process (default true) |
| `PAYROLL_EMPLOYER_NAME`, `PAYROLL_EMPLOYER_ADDRESS`, `PAYROLL_DEFAULT_LOCATION` | PDF branding and fallback location |

Monthly generation requests can be queued by the Payroll UI. The existing backend background worker (or standalone worker container) claims requests from the database, renders and uploads through the bounded document pool, and commits each successful draft independently. Progress is polled through the generation endpoint only while a request is active. Finished jobs are removed after processing, except for unresolved failures with their original payment date and retry reasons. Resolved failures are cleaned when subsequent generation succeeds. An interrupted worker can resume queued requests without regenerating committed drafts. Configure PAYROLL_PDF_CONCURRENCY and PAYROLL_UPLOAD_CONCURRENCY in the backend/worker environment (1–16 each), then restart the affected processes to apply changes. The default limits are 4 render slots and 8 upload slots per process.

PDF previews use a per-process memory cache for successful cloud PDFs and annual tax draft renderings (60-second expiry with automatic memory cleanup, up to 64 documents and 16 MiB). Authorization runs on every request. Explicit downloads and publication verification read storage directly.

Configure private values through the local environment or deployment platform. Use independent signing and encryption keys and retain the encryption key across deployments.

For local Google Drive storage, configure `PAYSLIP_GOOGLE_DRIVE_FOLDER_ID` and `PAYSLIP_GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE`. Use a dedicated private Payroll folder and store the service account JSON outside the repository. Payroll needs permission to list, create, read and trash managed files. Nucleus needs read access to published monthly payslips. Keep annual tax statement folders restricted to Payroll.

For S3, configure `PAYSLIP_S3_BUCKET` and `PAYSLIP_S3_REGION` in both systems. The AWS SDK uses the configured credential chain or an application role. Payroll needs `s3:ListBucket` on its managed prefixes and `s3:PutObject`, `s3:GetObject` and `s3:DeleteObject` on the document objects. Nucleus needs `s3:GetObject` on the `payslips/` prefix. Keep the bucket private and configure corresponding key permissions if using a customer-managed KMS key. Retain historical provider configuration for documents already stored there.

### 4. Apply migrations and create a Payroll Admin

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m create_payroll_operator finance@example.test Finance Operator
```

Use the actual work email when creating the admin. For Google login, it must match the authorized Google account. To enable password login for the same registered admin, run:

```powershell
.\.venv\Scripts\python.exe set_payroll_password.py finance@example.test
```

The password command prompts without echoing the password. New passwords must contain 12–128 characters and pass the same common-password, personal-information and predictable-pattern checks as Nucleus. Existing password hashes remain valid, and only salted PBKDF2-SHA256 hashes are stored. Payroll passwords are independent of Nucleus passwords. Five failed attempts per email within 15 minutes cause a temporary restriction; source attempts are capped at 600 per minute. Counters are shared in PostgreSQL.

### 5. Start the backend

From the backend directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
```

The [API documentation](http://127.0.0.1:8001/docs) and [database health endpoint](http://127.0.0.1:8001/health/db) are available locally.

See the [frontend setup guide](../frontend/README.md) to start the web application. Signing out or changing the password revokes all existing Payroll sessions for that staff account. Use HTTPS outside local development.

## Payroll Admin workflow

1. **Employees** — click Sync employees to load the Nucleus directory into Payroll's database. The employee code identifies the employee across systems. The integration fetches employee code, name, work email, active status, designation, bank name, account number, PAN and UAN in one paginated endpoint. Missing optional fields return null; existing locally entered details are preserved. Inactive Nucleus entries deactivate the local payroll profile, and reactivated employees are restored. The latest synchronization result shows added, updated, deactivated, reactivated, unchanged and failed counts alongside the last successful sync time. A sync with no changes updates the timestamp without adding employee audit events. Open an employee to edit profile details, saved salary structure, tax profile, monthly adjustments and view payslip history. Full account, PAN and UAN are encrypted at rest and displayed to Payroll Admins; payslip PDFs use masked values. Profile audits record changed field names without sensitive values.
2. **Annual tax** — create and activate an editable financial-year policy for the old or new regime. Slabs, standard deduction, rebate, surcharge and cess are saved in the database. FY 2026-27 form defaults are editable reference values. Set an employee's tax applicability, regime and employment dates, then save the salary structure. The backend creates a salary-based tax calculation draft when setup is complete. Review the statement in the inline PDF viewer, approve it, then publish it. Annual statements remain available to Payroll Admins in the published history. Monthly TDS uses an eligible published computation and actual TDS already deducted.
3. **Payroll runs** — choose a month and review eligible employees, missing setup and already generated payslips. Select one or more ready employees to generate drafts. Optional monthly adjustments are earnings or deductions and apply to the selected month only. The saved compensation version remains effective until revised.
4. **Review and publication** — select a generated payslip to open its PDF beside the list. Review, reject, edit monthly adjustments or regenerate; then approve and publish one or multiple approved drafts. Published status and Nucleus delivery status remain visible. Corrections create a new version, and the previous published version remains available until the correction is published. Historical published versions are preserved in Payroll.
5. **Published history** — view and download stored monthly payslips and annual statements. Export the latest published monthly payslip metadata as CSV or Excel from the selected month for manual Nucleus import. Exports contain metadata only, including employee code, pay period, name, storage reference, version and replacement reference; salary figures and bank identifiers are excluded. PDF downloads and metadata exports are audited.
6. **Settings and audit history** — configure automatic draft generation and review payroll activity, including the acting administrator, employee, period and action. The scheduler runs in Asia/Kolkata on the selected date, clamps dates 29-31 to the last day of short months, and recovers a missed date within the current month. It generates missing eligible drafts without overwriting existing ones. Publication requires admin action.

### Relevant API routes

All Payroll backend routes in this table are under `/api/1.0` and require appropriate staff authorization except sign-in.

| Operation | Route |
| --- | --- |
| Google and password login | `POST /userlogin/google`, `POST /userlogin`, `POST /userlogout` |
| Sync and list employees | `POST /employees/sync`, `GET /employees/sync-status`, `GET /employees` |
| Employee profile | `GET /employees/{employee_id}`, `PUT /employees/{employee_id}` |
| Compensation versions | `POST /createCompensationVersion`, `GET /getActiveCompensation`, `GET /getCompensationHistory` |
| Monthly inputs | `GET` and `PUT /employees/{employee_id}/monthly-inputs/{pay_period}` |
| Tax policy and profile | `POST /createTaxPolicy`, `POST /activateTaxPolicy`, `POST /saveEmployeeTaxProfile` |
| Annual tax workflow | `POST /calculateAnnualTax`, `POST /reviewAnnualTax`, `POST /publishAnnualTax` |
| Annual tax PDFs and history | `GET /previewAnnualTaxStatement`, `GET /downloadAnnualTaxStatement`, `GET /getPublishedAnnualTaxStatements` |
| Payroll readiness and generation | `GET /orchestration/payroll/readiness`, `POST /orchestration/payroll/generate` |
| Monthly review and publication | `POST /reviewPayslip`, `POST /rejectPayslip`, `POST /publishPayrollRun` |
| Regeneration and recovery | `POST /payslips/{payslip_code}/regenerate`, `POST /payslips/{payslip_code}/recover-pdf` |
| Payslip PDFs and history | `GET /getAdminPayslips`, `GET /getPublishedPayslips`, `GET /viewAdminPayslip`, `GET /downloadAdminPayslip` |
| Nucleus metadata | `GET /payslips/{payslip_code}/nucleus-sync`, `POST /payslips/{payslip_code}/nucleus-sync/retry`, `GET /exportPayrollReport` |
| Schedule and audit | `GET` and `PUT /payroll/schedule`, `GET /getPayrollAuditEvents` |

The backend generation API accepts an optional payment date inside the selected pay period. The current UI defaults it to month-end. Published annual statements and metadata exports are restricted to Payroll Admins.

## Nucleus integration

Nucleus must include the employee-directory extension that returns all Payroll fields using the original `payroll.employees.read` permission. The existing `payroll.payslips.write` permission authorizes metadata ingestion. The integration key stays in the Payroll backend, and no additional profile permission is required.

When a monthly payslip is published, Payroll commits a metadata job alongside the published record in `payroll_nucleus_sync`. A background worker submits metadata to Nucleus with a stable idempotency key. Nucleus resolves the employee code and stores the published metadata. Replacements reference the previous accepted Nucleus payslip code when applicable. Employees use the existing authenticated Nucleus payslip list, view and download APIs; annual tax statements remain in Payroll.

Delivery has three persisted statuses: pending, sent and failed. Independent employee deliveries run concurrently, each with its own queue row and idempotency key. Corrected versions wait for their preceding published version's Nucleus receipt. Temporary failures automatically retry with increasing delays up to 15 minutes. Terminal Nucleus rejections stop automatic retries and expose an error reason in Payroll. Payroll Admins can retry failed deliveries after resolving the error. Retry attempts and successful delivery times are recorded. Ambiguous failures retain the original idempotency key; a confirmed rejection can use a new key to avoid replaying the rejected receipt. Previously published records may have no recorded delivery timestamp. The published-history CSV and Excel exports support manual metadata import using the existing Nucleus import endpoint.

## Document storage and recovery

Monthly payroll generation prepares calculation snapshots on the database thread and renders and uploads documents concurrently. A reusable Chromium instance per process opens isolated browser contexts. Annual tax preview and publication use the same renderer, and the frontend submits up to eight annual publication requests concurrently. Monthly generation commits each successful draft independently and cleans unreferenced uploads after failures. Monthly publication uses the same bounded worker pool to verify selected PDFs concurrently against storage before committing publication and creating metadata delivery records. Uploads and publication checks share the cloud I/O limit.

PostgreSQL stores calculations, version snapshots and private PDF references. Monthly PDFs use `PAYSLIP_<employee_code>_<YYYY-MM>_v<version>_<payslip_code>.pdf` in year and employee-code folders (under the `payslips/` prefix in S3). Annual tax files use `annual-tax-statements/<financial-year>/<employee-code>/TAX_STATEMENT_<employee_code>_<financial-year>_v<version>_<upload-id>.pdf`. Unique storage names allow a failed attempt to be retried while database versions remain consistent. Previous published documents and legacy file references remain readable.

For Drive or S3, successful uploads remove temporary local render files. On a failed database transaction, cleanup checks committed document references before deletion. The backend reconciles local managed PDFs and the configured cloud provider at startup and every five minutes. It protects all referenced documents, including prior published versions and files in progress, and retries cleanup of unreferenced documents when storage becomes reachable. Drive cleanup moves files to trash. Missing and unreadable monthly PDF reports are available at `/api/1.0/listPayslipsMissingDocuments` and `/api/1.0/listPayslipsUnreadableDocuments`.

To migrate previously published local annual statements into configured cloud storage, run from the backend directory:

```powershell
.\.venv\Scripts\python.exe -m migrate_annual_tax_storage --admin-email finance@example.test
```

The command updates the database reference after successful upload and skips statements already stored in the cloud. Subsequent reconciliation removes unreferenced local copies.

## Operation timing

Payroll operation timings are written to the backend or worker process log with the `PAYROLL_TIMING` prefix. Durations are in milliseconds. Monthly generation and publication include batch counts, while individual PDF renders, uploads, retrievals and review or publication API requests include their own timings.

For containerized development, follow the API and worker logs from the repository root.

```powershell
docker compose -f compose.yaml -f compose.app.yaml logs -f backend worker
```

The frontend browser console records PDF download and time-to-first-page durations, along with the total annual tax publication batch duration because annual statements are published through concurrent individual API requests.

## Testing

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location
```

The GitHub Actions workflow validates dependencies and Docker Compose configuration. The backend regression tests cover salary calculations, payment dates, password policy and S3 operations using a mocked storage client. To include synchronization, metadata retry, session revocation, PDF recovery and cleanup tests, start local PostgreSQL and run the isolated-schema integration suite from the backend directory.

```powershell
$env:PAYROLL_RUN_DB_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Calculation and document behavior

- Payroll uses a fixed 30-day proration basis. Employees employed throughout the entire month receive 30 paid days, including February. Partial employment months use overlapping calendar days capped at 30. Loss-of-pay days are currently zero.
- Salary versions apply from their effective date. A missing earlier salary version can be saved before the first configured version and ends the day before that version starts. For a tax-applicable employee, review and publish the revised annual tax calculation to generate the earlier month's payslip. Historical payroll credits TDS already deducted on published payslips for other months in the financial year.
- Annual tax calculations use salary earnings, Payroll TDS already deducted and the saved tax policy, including the standard deduction. Employee-specific deductions and other or previous-employer income are outside the current salary-only scope. The annual tax computation statement is an internal Payroll document.
- Published PDFs remain available through the private storage reference. Payroll Admins can call `POST /payslips/{payslip_code}/recover-pdf` to restore a published monthly PDF at the original S3 key or local path from its saved calculation. A trashed Drive file can be restored with the same ID. A permanently deleted Drive file requires a replacement publication because a new Drive ID would invalidate the Nucleus reference.

## Project structure

| Path | Responsibility |
| --- | --- |
| `main.py` | FastAPI application and background workers |
| `endpoints/` | HTTP routes and authorization |
| `models/` | SQLAlchemy database models |
| `schemas/` | Request and response validation |
| `services/` | Payroll calculations, Nucleus integration and document storage |
| `payslips/` | PDF templates and rendering |
| `alembic/` | Database migrations |
| `tests/` | Backend regression tests |

## Deployment configuration

Configure persistent PostgreSQL, private document storage, the Nucleus integration, Google OAuth and the application environment. Install the PDF rendering browser and apply Alembic migrations before starting the backend. Use the hosting platform's host and port with Uvicorn without development reload, and configure HTTPS.

The backend Dockerfile includes Python dependencies and Playwright Chromium. The same image supports two runtime commands.

| Process | Command |
| --- | --- |
| API | `python -m uvicorn main:app --host 0.0.0.0 --port 8001` |
| Worker | `python -m worker` |

Set `PAYROLL_RUN_BACKGROUND_WORKERS=false` for API containers when running the standalone worker. The worker runs queued payroll generation, the payroll schedule, Nucleus metadata delivery and document cleanup. Both containers use the same PostgreSQL database and document storage configuration. For local filesystem storage, provide a shared persistent volume; for cloud storage, use the configured private bucket or Drive folder.
