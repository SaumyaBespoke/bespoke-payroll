# Payroll admin web app

From the frontend directory:

1. Run `npm ci`.
2. Copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_GOOGLE_CLIENT_ID` to the Payroll Google web client ID. Set `PAYROLL_API_URL` to the Payroll backend origin. Configure the matching authorized JavaScript origin in Google OAuth.
3. Run `npm run dev` (port 3001). Start the Payroll backend separately; the backend must have its migrations applied and its own Google client, admin registration, storage, and Nucleus integration configured.

The UI uses the server-side Next route handlers for login and authenticated Payroll operations. A short-lived HttpOnly cookie holds the Payroll JWT. The browser does not receive the integration key. The server proxies only the named Payroll administrative routes. Production deployment should use HTTPS.

The Tailwind theme in `app/globals.css` defines the shared palette. Reusable controls and modal/table components are in `components`, API and query logic in `lib`, and dashboard, employees, payroll runs, tax, audit history, and schedule views in `features`.

The backend currently restricts published PDF access by admins and does not expose employee-specific payslip history. The UI displays published status and Nucleus delivery status without bypassing those access checks. The audit UI reflects the current backend audit endpoint.

Run `npm run typecheck` and `npm run build` to validate changes.
