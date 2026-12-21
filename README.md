# Bespoke Payroll

Standalone Payroll Admin application for Finance, with a FastAPI backend, a Next.js frontend and its own PostgreSQL database. Payroll manages employee compensation, annual tax, monthly payslips, review, publication, corrections and audit history. Nucleus supplies employee information and delivers published payslips to employees using private document references.

## Local setup (Windows)

Install Python 3.12, Node.js 22, Git and Docker Desktop with Docker Compose. Run the following commands from the repository root.

### 1. Configure PostgreSQL

Copy the environment templates once, then edit the local files.

```powershell
Copy-Item .env.example .env
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env.local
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
npm --prefix frontend ci --no-audit --no-fund
```

### 3. Configure the backend

Use [backend/.env.example](backend/.env.example) as the list of backend settings. In particular:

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
| `PAYROLL_EMPLOYER_NAME`, `PAYROLL_EMPLOYER_ADDRESS`, `PAYROLL_DEFAULT_LOCATION` | PDF branding and fallback location |

Generate separate secrets and put them in the local backend environment. Retain the encryption key securely so existing identifiers remain decryptable.

```powershell
.\backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\backend\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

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

The password command prompts without echoing the password. Passwords must contain at least eight characters, and only salted PBKDF2-SHA256 hashes are stored. Payroll passwords are independent of Nucleus passwords. Five failed attempts per email within 15 minutes cause a temporary restriction; source attempts are capped at 600 per minute. Counters are shared in PostgreSQL.

### 5. Start the backend and frontend

From the backend directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
```

The [API documentation](http://127.0.0.1:8001/docs) and [database health endpoint](http://127.0.0.1:8001/health/db) are available locally.

In another terminal, from the repository root:

```powershell
npm --prefix frontend run dev
```

The frontend is available at [http://localhost:3001](http://localhost:3001). Configure `frontend/.env.local` with `PAYROLL_API_URL=http://127.0.0.1:8001`, `NEXTAUTH_URL=http://localhost:3001`, and a random `NEXTAUTH_SECRET` of at least 32 characters. Google login additionally requires `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, with the redirect URI `http://localhost:3001/api/auth/callback/google` registered in Google Cloud. Password login works without Google OAuth configuration. See [frontend setup](frontend/README.md).

If the backend port changes, update `PAYROLL_API_URL`. The frontend exchanges Google identity tokens or email/password credentials server-side and stores the 30-minute Payroll JWT inside NextAuth's encrypted HttpOnly cookie. Use HTTPS outside local development.

## Payroll Admin workflow

1. **Employees** — click Sync employees to load the Nucleus directory into Payroll's database. The employee code identifies the employee across systems. The integration fetches employee code, name, work email, active status, designation, bank name, account number, PAN and UAN in one paginated endpoint. Missing optional fields return null; existing locally entered details are preserved. Inactive Nucleus entries deactivate the local payroll profile. Open an employee to edit profile details, saved salary structure, tax profile, monthly adjustments and view payslip history. Full account, PAN and UAN are encrypted at rest and displayed to Payroll Admins; payslip PDFs use masked values. Profile audits record changed field names without sensitive values.
2. **Annual tax** — create and activate an editable financial-year policy for the old or new regime. Slabs, standard deduction, rebate, surcharge and cess are saved in the database. FY 2026-27 form defaults are editable reference values. Set an employee's tax applicability, regime and employment dates, then save the salary structure. The backend creates a salary-based tax calculation draft when setup is complete. Review the statement in the inline PDF viewer, approve it, then publish it. Annual statements remain available to Payroll Admins in the published history. Monthly TDS uses an eligible published computation and actual TDS already deducted.
3. **Payroll runs** — choose a month and review eligible employees, missing setup and already generated payslips. Select one or more ready employees to generate drafts. Optional monthly adjustments are earnings or deductions and apply to the selected month only. The saved compensation version remains effective until revised.
4. **Review and publication** — select a generated payslip to open its PDF beside the list. Review, reject, edit monthly adjustments or regenerate; then approve and publish one or multiple approved drafts. Published status and Nucleus delivery status remain visible. Corrections create a new version, and the previous published version remains available until the correction is published. Historical published versions are preserved in Payroll.
5. **Published history** — view and download stored monthly payslips and annual statements. Export the latest published monthly payslip metadata as CSV or Excel from the selected month for manual Nucleus import. Exports contain metadata only, including employee code, pay period, name, storage reference, version and replacement reference; salary figures and bank identifiers are excluded. PDF downloads and metadata exports are audited.
6. **Settings and audit history** — configure automatic draft generation and review payroll activity, including the acting administrator, employee, period and action. The scheduler runs in Asia/Kolkata on the selected date, clamps dates 29-31 to the last day of short months, and recovers a missed date within the current month. It generates missing eligible drafts without overwriting existing ones. Publication requires admin action.

### Relevant API routes

All Payroll backend routes in this table are under `/api/1.0` and require appropriate staff authorization except sign-in.

| Operation | Route |
| --- | --- |
| Google and password login | `POST /userlogin/google`, `POST /userlogin` |
| Sync and list employees | `POST /employees/sync`, `GET /employees` |
| Employee profile | `GET /employees/{employee_id}`, `PUT /employees/{employee_id}` |
| Compensation versions | `POST /createCompensationVersion`, `GET /getActiveCompensation`, `GET /getCompensationHistory` |
| Monthly inputs | `GET` and `PUT /employees/{employee_id}/monthly-inputs/{pay_period}` |
| Tax policy and profile | `POST /createTaxPolicy`, `POST /activateTaxPolicy`, `POST /saveEmployeeTaxProfile` |
| Annual tax workflow | `POST /calculateAnnualTax`, `POST /reviewAnnualTax`, `POST /publishAnnualTax` |
| Annual tax PDFs and history | `GET /previewAnnualTaxStatement`, `GET /downloadAnnualTaxStatement`, `GET /getPublishedAnnualTaxStatements` |
| Payroll readiness and generation | `GET /orchestration/payroll/readiness`, `POST /orchestration/payroll/generate` |
| Monthly review and publication | `POST /reviewPayslip`, `POST /rejectPayslip`, `POST /publishPayrollRun` |
| Regeneration | `POST /payslips/{payslip_code}/regenerate` |
| Payslip PDFs and history | `GET /getAdminPayslips`, `GET /getPublishedPayslips`, `GET /viewAdminPayslip`, `GET /downloadAdminPayslip` |
| Nucleus metadata | `GET /payslips/{payslip_code}/nucleus-sync`, `GET /exportPayrollReport` |
| Schedule and audit | `GET` and `PUT /payroll/schedule`, `GET /getPayrollAuditEvents` |

The backend generation API accepts an optional payment date inside the selected pay period. The current UI defaults it to month-end. Published annual statements and metadata exports are restricted to Payroll Admins.

## Nucleus integration

Nucleus must include the employee-directory extension that returns all Payroll fields using the original `payroll.employees.read` permission. The existing `payroll.payslips.write` permission authorizes metadata ingestion. The integration key stays in the Payroll backend, and no additional profile permission is required.

When a monthly payslip is published, Payroll commits a metadata job alongside the published record in `payroll_nucleus_sync`. A background worker submits metadata to Nucleus with a stable idempotency key. Nucleus resolves the employee code and stores the published metadata. Replacements reference the previous accepted Nucleus payslip code when applicable. Employees use the existing authenticated Nucleus payslip list, view and download APIs; annual tax statements remain in Payroll.

Delivery has three persisted statuses: pending, sent and failed. Temporary failures automatically retry with increasing delays up to 15 minutes. Terminal Nucleus rejections stop automatic retries and expose an error reason in Payroll. The published-history CSV and Excel exports support manual metadata import using the existing Nucleus import endpoint.

## Document storage and recovery

PostgreSQL stores calculations, version snapshots and private PDF references. Monthly PDFs use `PAYSLIP_<employee_code>_<YYYY-MM>_v<version>_<payslip_code>.pdf` in year and employee-code folders (under the `payslips/` prefix in S3). Annual tax files use `annual-tax-statements/<financial-year>/<employee-code>/TAX_STATEMENT_<employee_code>_<financial-year>_v<version>_<upload-id>.pdf`. Unique storage names allow a failed attempt to be retried while database versions remain consistent. Previous published documents and legacy file references remain readable.

For Drive or S3, successful uploads remove temporary local render files. On a failed database transaction, cleanup checks committed document references before deletion. The backend reconciles local managed PDFs and the configured cloud provider at startup and every five minutes. It protects all referenced documents, including prior published versions and files in progress, and retries cleanup of unreferenced documents when storage becomes reachable. Drive cleanup moves files to trash. Missing and unreadable monthly PDF reports are available at `/api/1.0/listPayslipsMissingDocuments` and `/api/1.0/listPayslipsUnreadableDocuments`.

To migrate previously published local annual statements into configured cloud storage, run from the backend directory:

```powershell
.\.venv\Scripts\python.exe -m migrate_annual_tax_storage --admin-email finance@example.test
```

The command updates the database reference after successful upload and skips statements already stored in the cloud. Subsequent reconciliation removes unreferenced local copies.

## Validation and current limitations

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run build
Push-Location backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location
```

The GitHub Actions workflow validates dependencies and Docker Compose configuration. The backend regression tests cover full-month and partial-month salary calculations and salary-only tax projection; broader integration coverage remains pending.

Current scope and remaining work:

- Payroll uses a fixed 30-day proration basis. Employees employed throughout the entire month receive 30 paid days, including February. Partial employment months use overlapping calendar days capped at 30. Loss-of-pay days are currently zero.
- Annual tax calculations use salary earnings, Payroll TDS already deducted and the saved tax policy, including the standard deduction. Employee-specific deductions and other or previous-employer income are outside the current salary-only scope. The annual tax computation statement is an internal Payroll document.
- The synchronization response currently reports added, updated and total counts. Last successful sync time, separate deactivation/error counts and manual retry of terminal metadata failures remain pending.
- Admin-selectable payment date in the UI, password reset, failed-login audit records, immediate session revocation and MFA for password sign-in remain pending. Use HTTPS and restrict privileged access outside local development.
- Published PDFs remain available through the private storage reference. Orphan cleanup is implemented; recovery of a missing previously referenced PDF remains an operational task.
