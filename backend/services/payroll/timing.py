"""Operational timings for payroll actions without logging financial data."""
import logging
from contextlib import contextmanager
from time import perf_counter


logger = logging.getLogger("uvicorn.error.payroll.timing")


def elapsed_ms(started):
    return round((perf_counter() - started) * 1000, 1)


def log_timing(operation, started, **details):
    fields = " ".join(f"{key}={value}" for key, value in details.items())
    logger.info("PAYROLL_TIMING operation=%s duration_ms=%.1f %s", operation, elapsed_ms(started), fields)


@contextmanager
def timed_operation(operation, **details):
    started = perf_counter()
    status = "failed"
    try:
        yield
        status = "success"
    finally:
        log_timing(operation, started, status=status, **details)


TIMED_ROUTES = frozenset(f"/{path}" for path in (
    "orchestration/payroll/generate", "calculatePayrollRun", "reviewPayslip", "rejectPayslip",
    "publishPayslip", "publishPayrollRun", "orchestration/payroll/approve-and-publish",
    "calculateAnnualTax", "reviewAnnualTax", "publishAnnualTax", "previewAnnualTaxStatement",
    "downloadAnnualTaxStatement", "viewAdminPayslip", "downloadAdminPayslip",
    "getAdminPayslips", "getPayrollRuns",
    "payslips/{payslip_code}/regenerate", "payslips/{payslip_code}/edit", "payslips/{payslip_code}/recover-pdf",
    "correctPayslip", "replaceRejectedPayslip",
))


class PayrollTimingMiddleware:
    """Measure completed HTTP responses using the route template, without logging parameters."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = perf_counter()
        status = 500

        async def send_response(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        finally:
            route = getattr(scope.get("route"), "path", None)
            if route and route.removeprefix("/api/1.0") in TIMED_ROUTES:
                log_timing("api_request", started, method=scope["method"],
                           route=route.removeprefix("/api/1.0"), http_status=status)
