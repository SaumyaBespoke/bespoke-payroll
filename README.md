# Bespoke Payroll

Standalone Payroll Admin application for employee compensation, annual tax, monthly payslip generation, review, publication and audit history. Payroll synchronizes employee profiles from Nucleus and delivers published monthly payslip metadata.

## Application components

| Component | Technology | Local access |
| --- | --- | --- |
| Backend | FastAPI, SQLAlchemy, Alembic, Playwright | http://localhost:8001 |
| Frontend | Next.js, React, TypeScript, TanStack Query | http://localhost:3001 |
| Database | PostgreSQL 16 | localhost:5433 |
| PDF storage | Local filesystem, Google Drive or AWS S3 | Private storage |

## Getting started

1. Install Python 3.12, Node.js 22, Git and Docker Desktop with Docker Compose.
2. Follow the [backend guide](backend/README.md) to configure PostgreSQL, run migrations, register a Payroll Admin and start the API.
3. Follow the [frontend guide](frontend/README.md) to configure authentication and start the web application.
4. Sign in, synchronize employees, configure tax policies and salary structures, and generate payroll drafts.

Use the provided environment templates to configure the application locally or through your deployment platform.

## Documentation

- [Backend setup, storage, API reference and deployment](backend/README.md)
- [Frontend setup and workflows](frontend/README.md)
- [Interactive API documentation](http://127.0.0.1:8001/docs) when the backend is running.

## Containerized development

The base Compose file runs PostgreSQL. The application Compose overlay builds the backend and frontend images and runs the migration, API, background worker and frontend services. The API and worker share the backend image, database and document volume.

After creating the environment files described in the setup guides, run from the repository root.

```powershell
docker compose -f compose.yaml -f compose.app.yaml build backend frontend
docker compose -f compose.yaml -f compose.app.yaml up -d --no-build
docker compose -f compose.yaml -f compose.app.yaml ps
```

The local app containers use local PDF storage, the Compose PostgreSQL service and the Nucleus backend on the host by default. To select a different container configuration, set the following environment variables in the Compose environment.

| Variable | Purpose |
| --- | --- |
| `PAYROLL_CONTAINER_DATABASE_URL` | Explicit PostgreSQL connection URL when necessary (including URL-encoded credentials) |
| `NUCLEUS_CONTAINER_API_URL` | Nucleus origin reachable from the container |
| `CONTAINER_PAYSLIP_STORAGE_PROVIDER` | Local, Drive or S3 provider (`local`, `google_drive`, `s3`) |
| `CONTAINER_BACKEND_PORT` | Host port for the API (default 8001) |
| `CONTAINER_FRONTEND_PORT` | Host port for the frontend (default 3001) |
| `CONTAINER_FRONTEND_URL` | Browser-facing frontend origin (default http://localhost:3001) |

The migration service completes before the API and worker start. Local storage supports draft generation and review, and monthly publication to Nucleus requires an accessible private S3 or Google Drive document reference. Production deployments can use the same images with managed PostgreSQL, private S3 storage and runtime environment configuration. Provide the Google Drive credentials via a mounted file if using that provider in containers.
