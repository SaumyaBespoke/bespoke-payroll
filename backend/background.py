"""Background services shared by the API and standalone worker process."""
import asyncio

from services.payroll.generation_jobs import run_generation_jobs
from services.payroll.nucleus_sync import run_publication_sync
from services.payroll.scheduling import run_scheduler
from services.payroll.storage.reconciliation import run_document_cleanup


def start_background_tasks(stop):
    return [asyncio.create_task(service(stop)) for service in (
        run_publication_sync, run_scheduler, run_document_cleanup, run_generation_jobs,
    )]
