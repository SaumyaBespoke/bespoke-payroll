"""Client for the scoped Nucleus Payroll integration API."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NucleusError(Exception):
    def __init__(self, message: str, *, retryable: bool = True, rejection_confirmed: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.rejection_confirmed = rejection_confirmed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the integration key to a redirected host.
        return None


def nucleus_request(path: str, body: dict | None = None) -> dict:
    base_url = os.getenv("NUCLEUS_API_BASE_URL", "").strip().rstrip("/")
    key = os.getenv("NUCLEUS_PAYROLL_INTEGRATION_KEY", "").strip()
    if not base_url or not key:
        raise NucleusError("Nucleus integration is not configured")
    request = Request(
        f"{base_url}/api/1.0/integrations/payroll/{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-Nucleus-Integration-Key": key, "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise NucleusError(f"Nucleus returned HTTP {exc.code}",
                           retryable=exc.code >= 500 or exc.code in (401, 403, 429)) from exc
    except (OSError, ValueError, URLError) as exc:
        raise NucleusError("Nucleus is temporarily unavailable or returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise NucleusError("Nucleus returned an invalid response")
    return result


def fetch_employee_directory() -> list[dict]:
    employees = []
    offset, limit = 0, 500
    while True:
        response = nucleus_request("employees?" + urlencode({
            "offset": offset, "limit": limit, "active_only": "false",
        }))
        try:
            rows = response["employees"]
            total = int(response["total"])
            for row in rows:
                if row["is_active"] is True and not all(field in row for field in (
                    "designation", "bank_name", "account_number", "pan_number", "uan_number"
                )):
                    raise ValueError("Incomplete employee profile")
                employees.append({**row, "employee_code": str(int(row["employee_code"]))})
            offset += len(rows)
            if offset >= total:
                return employees
            if not rows:
                raise ValueError("Incomplete employee directory")
        except (KeyError, TypeError, ValueError) as exc:
            raise NucleusError("Nucleus returned invalid employee directory data") from exc
