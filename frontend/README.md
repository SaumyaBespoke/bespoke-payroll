# Payroll Admin web app

From the frontend directory:

1. Run `npm ci`.
2. Copy `.env.example` to `.env.local`. Set `PAYROLL_API_URL` to the running Payroll backend origin (default `http://127.0.0.1:8001`), `NEXTAUTH_URL=http://localhost:3001`, and a random `NEXTAUTH_SECRET` of at least 32 characters. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to enable Google sign-in, register `http://localhost:3001/api/auth/callback/google` in Google Cloud, and configure the same client ID in backend `GOOGLE_OAUTH_CLIENT_IDS`.
3. Run `npm run dev` (port 3001). Start the backend separately with its migrations applied, registered Payroll Admin, private storage, identifier encryption key and Nucleus integration configured. A locally configured staff password can be used independently of Google OAuth.

NextAuth exchanges Google ID tokens or email/password credentials with the backend on the server. It keeps the Payroll JWT in an encrypted HttpOnly session cookie. The proxy forwards only allowed Payroll staff routes. The browser never receives the Nucleus integration key. Production requires HTTPS.

The shared theme is defined in `app/globals.css`. Components, API/query logic and the feature screens live in `components`, `lib` and `features`. TanStack Query caches server data and refreshes affected views after changes. The Overview, Annual tax, Employees, Payroll runs, Audit history and Settings screens share the same navigation and palette.

Payroll runs shows readiness, generation, monthly adjustments, status and an inline PDF review workspace. Annual tax uses the same review layout. Published history provides private PDF viewing and downloading across previous versions. Monthly metadata is exported in CSV or Excel format for Nucleus import. The employee profile supports saved salary and tax details, month-specific adjustments, encrypted identifiers and payslip history. The UI displays pending, sent and failed Nucleus delivery states and polls pending deliveries.

Run `npm run typecheck` and `npm run build` to validate changes. See the [main README](../README.md) for backend setup, workflows and current limitations.
