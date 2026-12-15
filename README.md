# Bespoke Payroll

This repository starts with local development configuration for a standalone
payroll application. The backend will use FastAPI, the admin frontend will use
Next.js, and PostgreSQL will hold payroll application records.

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

Alembic will create the application tables once the backend schema and initial
migration exist. This setup creates an empty database.

### 3. Install dependencies

```powershell
py -3.12 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m pip check
npm --prefix frontend ci --no-audit --no-fund
```

PostgreSQL runs in Docker and the API and frontend will run directly on your
machine during development. Planned local ports are `8001` for FastAPI and
`3001` for Next.js. Their application entry points come in the next change.

## CI

The initial GitHub Actions workflow installs both sets of dependencies and
validates the Compose configuration. Application builds, tests and migration
checks can be added alongside their entry points.
