import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine
from endpoints import standalone
from endpoints.payroll import (
    admin_payslip_queue, compensation,
    orchestration, payslips, runs, settings, tax,
)

from services.payroll.nucleus_sync import run_publication_sync
from services.payroll.scheduling import run_scheduler
from services.payroll.storage.reconciliation import run_document_cleanup


@asynccontextmanager
async def lifespan(app):
    stop = asyncio.Event()
    tasks = [asyncio.create_task(run_publication_sync(stop)), asyncio.create_task(run_scheduler(stop)),
             asyncio.create_task(run_document_cleanup(stop))]
    try:
        yield
    finally:
        stop.set()
        await asyncio.gather(*tasks)


app = FastAPI(title="Bespoke Payroll", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def database_health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable")

    return {"status": "ok", "database": "reachable"}

for route_group, tag in (
    (compensation.router, "Compensation"),
    (tax.router, "Tax"),
    (runs.router, "Pay runs"),
    (payslips.router, "Payslip workflow"),
    (admin_payslip_queue.router, "Payslip review"),
    (orchestration.router, "Payroll orchestration"),
    (standalone.router, None),
    (settings.router, "Payroll settings"),
):
    app.include_router(route_group, prefix="/api/1.0", tags=[tag] if tag else None)
