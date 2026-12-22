"""Process-wide bounded document pipeline shared by payroll and tax statements."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
import os


PDF_CONCURRENCY = max(1, min(16, int(os.getenv("PAYROLL_PDF_CONCURRENCY", "4"))))
UPLOAD_CONCURRENCY = max(1, min(16, int(os.getenv("PAYROLL_UPLOAD_CONCURRENCY", "4"))))
# Rendering and uploads overlap, but the number of in-flight documents is bounded.
executor = ThreadPoolExecutor(max_workers=PDF_CONCURRENCY + UPLOAD_CONCURRENCY, thread_name_prefix="payroll-document")
upload_slots = BoundedSemaphore(UPLOAD_CONCURRENCY)
