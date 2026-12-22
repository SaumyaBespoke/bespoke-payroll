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
