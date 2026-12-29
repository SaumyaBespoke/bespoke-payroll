import base64
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.async_api import async_playwright
from services.payroll.document_pipeline import PDF_CONCURRENCY
import asyncio
import atexit
from threading import Lock, Thread


ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = ROOT / "templates"
LOGO_PATH = TEMPLATES_DIR / "bespoke-logo.png"


MONEY = Decimal("0.01")
TEMPLATE_ENV = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def _as_decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Payslip snapshot contains an invalid monetary amount") from exc


def money(amount: Decimal | int | str | None, currency_symbol: str = "₹") -> str:
    return f"{currency_symbol}{_as_decimal(amount):,.2f}"


def net_pay_caption(amount: Decimal | int | str | None) -> str:
    """Return the numeric net-pay caption required by the existing template."""
    return f"{money(amount)} only"


def build_context_from_payslip_snapshot(snapshot: dict) -> dict:
    """Adapt one stored Payslip JSON snapshot to the existing PDF template."""
    employee = snapshot.get("employee", {}) or {}
    period = snapshot.get("period", {}) or {}
    totals = snapshot.get("totals", {}) or {}

    def format_rows(rows: list[dict]) -> list[dict]:
        return [
            {
                "label": row.get("label", "N/A"),
                "amount_formatted": money(row.get("amount")),
            }
            for row in rows
        ]

    gross = _as_decimal(totals.get("gross_earnings"))
    deductions = _as_decimal(totals.get("total_deductions"))
    net_pay = _as_decimal(totals.get("net_pay"))
    return {
        "employer": snapshot.get("employer", {}) or {},
        "employee": employee,
        "is_demo": snapshot.get("is_demo", False),
        "period": period,
        "additional_information": [item for item in snapshot.get("optional_items", []) if item["kind"] == "display"],
        "earnings_rows": format_rows(snapshot.get("earnings", []) or []),
        "deductions_rows": format_rows(snapshot.get("deductions", []) or []),
        "employer_contributions_rows": format_rows(snapshot.get("employer_contributions", []) or []),
        "totals": {
            "gross_formatted": money(gross),
            "deductions_formatted": money(deductions),
            "net_formatted": money(net_pay),
            "net_in_words": net_pay_caption(net_pay),
        },
        "meta": snapshot.get("meta", {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}),
    }

def render_template(template_name: str, context: dict) -> str:
    """Render one payroll document template with the shared company logo."""
    logo_uri = ""
    if LOGO_PATH.exists():
        encoded = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
        logo_uri = f"data:image/png;base64,{encoded}"
    render_context = {**context, "logo_uri": logo_uri}
    template = TEMPLATE_ENV.get_template(template_name)
    return template.render(**render_context)


def render_html(context: dict) -> str:
    """Render the existing monthly-payslip template."""
    return render_template("payslip.html", context)


class PdfRenderer:
    """One reusable Chromium instance with isolated, bounded page rendering."""

    def __init__(self):
        self.loop = asyncio.ProactorEventLoop() if os.name == "nt" else asyncio.new_event_loop()
        self.thread = Thread(target=self.loop.run_forever, name="payroll-pdf-renderer", daemon=True)
        self.playwright = None
        self.browser = None
        self.browser_lock = asyncio.Lock()
        self.pages = asyncio.Semaphore(PDF_CONCURRENCY)
        self.thread.start()

    async def get_browser(self):
        async with self.browser_lock:
            if self.browser is not None and self.browser.is_connected():
                return self.browser
            if self.playwright is None:
                self.playwright = await async_playwright().start()
            chrome_candidates = (
                os.getenv("PAYSLIP_CHROME_EXECUTABLE"),
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            )
            executable = next((path for path in chrome_candidates if path and Path(path).is_file()), None)
            self.browser = await self.playwright.chromium.launch(**({"executable_path": executable} if executable else {}))
            return self.browser

    async def render(self, html, css_path, output_path):
        async with self.pages:
            browser = await self.get_browser()
            context = await browser.new_context()
            try:
                page = await context.new_page()
                await page.set_content(html, wait_until="load")
                await page.add_style_tag(path=str(css_path))
                await page.emulate_media(media="print")
                await page.evaluate("document.fonts.ready")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                await page.pdf(path=str(output_path), format="A4", print_background=True,
                               margin={"top": "14mm", "right": "14mm", "bottom": "14mm", "left": "14mm"})
            finally:
                await context.close()

    async def _close(self):
        try:
            if self.browser is not None:
                await self.browser.close()
        finally:
            if self.playwright is not None:
                await self.playwright.stop()

    def close(self):
        try:
            asyncio.run_coroutine_threadsafe(self._close(), self.loop).result()
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()


_renderer = None
_renderer_lock = Lock()


def render_pdf(html: str, css_path: Path, out_pdf_path: Path) -> None:
    """Render through the process-wide browser, including monthly and annual PDFs."""
    global _renderer
    with _renderer_lock:
        if _renderer is None:
            _renderer = PdfRenderer()
        renderer = _renderer
    asyncio.run_coroutine_threadsafe(renderer.render(html, css_path, out_pdf_path), renderer.loop).result()


def close_pdf_renderer():
    global _renderer
    with _renderer_lock:
        if _renderer is not None:
            _renderer.close()
            _renderer = None


atexit.register(close_pdf_renderer)
