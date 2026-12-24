"""Process-wide bounded document pipeline shared by payroll and tax statements."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from threading import BoundedSemaphore
import os


PDF_CONCURRENCY = max(1, min(16, int(os.getenv("PAYROLL_PDF_CONCURRENCY", "4"))))
UPLOAD_CONCURRENCY = max(1, min(16, int(os.getenv("PAYROLL_UPLOAD_CONCURRENCY", "8"))))
DOCUMENT_WORKERS = PDF_CONCURRENCY + UPLOAD_CONCURRENCY
# Rendering, uploads and publication checks share a bounded worker pool.
executor = ThreadPoolExecutor(max_workers=DOCUMENT_WORKERS, thread_name_prefix="payroll-document")
upload_slots = BoundedSemaphore(UPLOAD_CONCURRENCY)


def completed_document_jobs(operation, jobs, *, limit=DOCUMENT_WORKERS):
    """Submit work continuously without flooding the shared executor queue."""
    jobs = iter(jobs)
    pending = {}

    def submit_next():
        next_job = next(jobs, None)
        if next_job is not None:
            context, arguments = next_job
            pending[executor.submit(operation, **arguments)] = context

    try:
        for _ in range(limit):
            submit_next()
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                context = pending.pop(future)
                yield context, future
                submit_next()
    finally:
        # Finish or cancel any pending work before the caller releases its
        # database/storage coordination locks.
        for future in pending:
            future.cancel()
        if pending:
            wait(pending)
