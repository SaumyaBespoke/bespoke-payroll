# Bespoke Payroll Frontend

Payroll Admin web application for employee setup, annual tax, monthly payroll generation, PDF review, publication and audit history. Built with Next.js, React, TypeScript, Tailwind CSS, NextAuth, TanStack Query and PDF.js.

## Prerequisites

- Node.js 22 and npm
- Running Payroll backend with its database migrations applied
- Registered Payroll Admin account

## Local setup

Run from the `frontend/` directory.

```powershell
npm ci
Copy-Item .env.example .env.local
```

Copy the environment template only if the local configuration file does not already exist.

### Environment configuration

| Variable | Purpose |
| --- | --- |
| `PAYROLL_API_URL` | Backend origin. Local default is `http://127.0.0.1:8001`. |
| `NEXTAUTH_URL` | Frontend URL. Local default is `http://localhost:3001`. |
| `NEXTAUTH_SECRET` | NextAuth session configuration |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client credential |

Configure private values in the local environment or deployment platform. For Google sign-in, register `http://localhost:3001/api/auth/callback/google` as the local OAuth callback and configure the matching client ID in the backend. Registered Payroll Admins can also sign in using an account password.

### Start the frontend

```powershell
npm run dev
```

Open [http://localhost:3001](http://localhost:3001). If the backend port changes, update the frontend API origin accordingly.

## Application structure

| Path | Responsibility |
| --- | --- |
| `app/` | Next.js application, authentication routes, API proxy and shared styles |
| `components/` | Shared layout, navigation, forms and PDF preview components |
| `features/` | Payroll, employee, tax, audit and settings screens |
| `lib/` | API client, shared types, authentication and query utilities |

TanStack Query manages server data and refreshes affected queries when records are updated. The shared visual theme is maintained in `app/globals.css`.

## User workflow

| Screen | Main actions |
| --- | --- |
| Overview | View payroll progress and open the current payroll run |
| Annual tax | Configure tax policies, employee tax profiles, calculate, review, approve and publish annual tax statements |
| Employees | Synchronize Nucleus employees, view employee details and configure compensation, tax profiles and monthly adjustments |
| Payroll runs | Select the pay period, review employee eligibility, generate drafts, review PDFs, approve, reject and publish |
| Published history | View and download published PDFs and historical versions, export monthly payslip metadata as CSV or Excel |
| Audit history | Search and filter payroll activity |
| Settings | Configure automatic payroll generation |

Monthly and annual tax review use an inline PDF viewer alongside the employee list. Payroll Admins can inspect individual documents and publish approved selections. Published monthly payslips display Nucleus delivery status. The backend exposes synchronization results, delivery timestamps and manual delivery retry through its API.

## Authentication and API requests

NextAuth exchanges Google identity tokens or staff email/password credentials with the Payroll backend server-side. The Payroll token is stored in an encrypted HttpOnly session cookie. The Next.js API proxy forwards authorized requests to the backend. Signing out revokes existing Payroll sessions for that staff account. Nucleus integration credentials and employee identifier encryption keys are configured on the backend.

## Validation

```powershell
npm run typecheck
npm run build
```

## Deployment configuration

Configure the production frontend URL, backend origin, OAuth credentials and NextAuth configuration through the hosting environment. Register the production Google callback URL and use HTTPS. Build and serve the application using the hosting platform or Next.js production server.

```powershell
npm ci
npm run build
npx next start
```

See the [backend guide](../backend/README.md) for API configuration, migrations and document storage.

The frontend Dockerfile builds Next.js standalone output and starts the packaged production server on port 3001. Runtime configuration is supplied by the deployment platform. See [containerized development](../README.md#containerized-development) for running the frontend with the API and background worker.
