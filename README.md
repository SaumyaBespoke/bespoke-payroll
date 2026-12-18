# Bespoke Payroll

Bespoke Payroll is a standalone FastAPI service for Finance. It owns salary
structures, tax policies and calculations, payroll runs, PDF generation,
review, publication, corrections, and audit history. It uses its
own PostgreSQL database and supports private S3 and Google Drive storage for payslips.

## Local setup on Windows

Install Python 3.12, Node.js, and Docker Desktop with Docker Compose. Run these
commands from the repository root in PowerShell.

### 1. Configure PostgreSQL

Copy the template once.

```powershell
Copy-Item .env.example .env
```

Set a local password in `POSTGRES_PASSWORD` and use the same password in
`DATABASE_URL`. A URL-safe password keeps the connection URL simple.
The example uses port `5433` on your machine and PostgreSQL's default port
`5432` inside the container. If you change the host port, update both
`POSTGRES_PORT` and `DATABASE_URL`. The real `.env` is ignored by Git.

### 2. Start the database

Start or unpause Docker Desktop, then run:

```powershell
docker compose up -d --wait postgres
docker compose ps
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT current_database();"'
```

On the first start with an empty named volume, PostgreSQL creates the database
and user from `.env`. The volume preserves the data across
`docker compose down` and subsequent starts. Changing the initialization
settings later does not change an existing database or its user's password.

Docker initializes the database and login. Alembic creates the payroll tables.

### 3. Install dependencies

```powershell
py -3.12 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m pip check
npm --prefix frontend ci --no-audit --no-fund
```

### 4. Configure and run the payroll backend

Keep your existing database configuration. Copy the missing payroll settings
from `.env.example` into `.env`. Generate a value for `PAYROLL_JWT_SECRET` by running the following command.

```powershell
.\backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set `GOOGLE_OAUTH_CLIENT_IDS` to the web OAuth client ID issued for Payroll.
When the Payroll web sign-in is added, its server-side auth configuration
will hold the client secret and exchange the Google ID token with the backend.
Set `GOOGLE_OAUTH_ALLOWED_DOMAINS` to restrict sign-in by Google Workspace domain.
Register staff using the Google work email they will use to sign in.

Set `PAYSLIP_STORAGE_PROVIDER=s3` in Payroll for new payslips and annual tax
statement PDFs. Set `PAYSLIP_S3_BUCKET` and `PAYSLIP_S3_REGION` in both apps to
the same private bucket and region. The AWS SDK loads credentials from an
AWS role in deployment or a configured AWS profile for local testing. Payroll
needs `s3:PutObject`, `s3:GetObject` and `s3:DeleteObject` for its PDF prefixes.
Nucleus needs `s3:GetObject` on `payslips/*`. Keep the bucket private. If it
uses a customer-managed KMS key, grant the corresponding key permissions too.

Keep `PAYSLIP_GOOGLE_DRIVE_FOLDER_ID` and
`PAYSLIP_GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE` configured for existing Drive
payslips. Select `PAYSLIP_STORAGE_PROVIDER=google_drive` to generate new
payslips in Drive. The backend Google service account needs permission to
upload and read under the restricted folder when using Drive for new PDFs.
Keep its JSON credentials outside the repo. `PAYSLIP_STORAGE_PROVIDER=local`
can test draft generation without publishing.

Run these commands from the repo root.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m create_payroll_operator finance@example.test Finance Operator
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
```

Open [API docs](http://127.0.0.1:8001/docs) or
[database health](http://127.0.0.1:8001/health/db). To run another command from
the repo root after stopping the server, use `Pop-Location`.

### Payroll workflow

1. Finance signs in with Google. The Payroll web auth server sends the Google
   ID token to `POST /api/1.0/userlogin/google`. Payroll verifies it, matches the
   verified email to an active registered Finance operator, and returns a
   Payroll JWT for Finance endpoints.
2. Get active employees from `GET /api/1.0/employees/directory` and submit the
   selected Nucleus employee code to `POST /api/1.0/employees`. Payroll verifies
   the code with Nucleus, then saves the directory name and code on a standalone
   employee profile. Use the returned payroll employee ID for compensation and
   tax operations. Register effective compensation and the employment and tax
   profile, then activate a Finance-approved tax policy for the period and regime.
3. Calculate, review, and publish the employee's annual tax computation.
   Monthly calculation draws TDS from an eligible published computation and
   reports why any employee was skipped.
4. Generate a monthly run, review draft payslips, and publish. A correction
   creates a new version. The employee's previous published version remains
   available while the replacement is a draft.
5. PostgreSQL holds payroll inputs, calculations, and document references.
   New payslip PDFs use the name `PAYSLIP_<employee_code>_<YYYY-MM>_v<version>.pdf`
   in year and employee-code folders. Drive uses the configured root folder.
   S3 uses the `payslips/` prefix. Existing document references remain valid.
   Cloud uploads remove the temporary local render copy. In S3 mode annual
   tax statement PDFs use a separate `annual-tax-statements/` prefix and are
   available only through Payroll Finance endpoints. Existing Drive payslips
   and local tax statements keep their original storage references.

### Nucleus integration

Set `NUCLEUS_API_BASE_URL` to the Nucleus backend origin and
`NUCLEUS_PAYROLL_INTEGRATION_KEY` to a key issued by Nucleus with
`payroll.employees.read` and `payroll.payslips.write`. Keep the key in the
Payroll backend. Both services need access to the configured private payslip
storage. Payroll uploads the file and Nucleus reads it for the employee.

When Finance publishes, Payroll commits a metadata job to
`payroll_nucleus_sync` alongside the payslip. While the API is running, its
background task submits that JSON to Nucleus with a stable idempotency key.
The payload includes the Nucleus employee code, pay period, version and PDF
location (S3 object key or Drive file ID). It contains no salary figures. Nucleus resolves the employee code and
writes its own published payslip row. Replacements reference the earlier
Nucleus payslip code when one exists.

Check delivery with `GET /api/1.0/payslips/{payslip_code}/nucleus-sync` as Finance.
Transient failures retry automatically. A rejected row is recorded as failed,
with the Nucleus rejection code. An employee can open the payslip in Nucleus
once its metadata has been accepted. The Finance web UI is a separate step.

## CI

The initial GitHub Actions workflow installs both sets of dependencies and
validates the Compose configuration. Application builds, tests and migration
checks can be added alongside their entry points.


### Monthly draft generation and individual adjustments

Apply the latest Payroll Alembic migration before starting the backend. The scheduler
is disabled initially. A Payroll Admin can GET or PUT
`/api/1.0/payroll/schedule` with `{"enabled": true, "day_of_month": 28}`.
It runs for the current month in Asia/Kolkata, clamps days 29–31 to the
last day of short months, and recovers a missed date within the current month.
Enable or change the schedule before the desired date. Use manual generation for
earlier periods. The backend must be running for scheduled generation. A
database row lock prevents multiple scheduler instances from generating the same
month simultaneously. Draft generation does not publish payslips.

POST `/api/1.0/orchestration/payroll/generate` accepts a pay period and optional
`employee_user_ids` for manual generation. Existing payslip versions are preserved.
GET/PUT `/api/1.0/employees/{employee_id}/monthly-inputs/{pay_period}` accepts a
list of optional items with a label, kind (earning, deduction, reimbursement,
display), and amount or display value. Items apply to that period only. Monetary
adjustments change payout; existing statutory inputs remain Finance-configured.
POST `/api/1.0/payslips/{payslip_code}/regenerate` creates a new unpublished
version using current saved inputs. Review it before publication.
POST `/api/1.0/orchestration/payroll/approve-and-publish` accepts selected
payslip codes. An omitted selection retains the existing publish-all behavior.
Payroll reviewers can use `/api/1.0/viewAdminPayslip` and
`/api/1.0/downloadAdminPayslip` for unpublished PDFs.

Nucleus reads published PDFs directly from private S3 (or the configured Drive
provider). Payroll sends the existing storage-provider metadata contract via the
Nucleus integration API. The employee-facing Payroll delivery endpoints are no
longer needed.
