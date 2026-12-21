"""Coordinate PDF generation and orphan cleanup across Payroll processes."""

from sqlalchemy import text


DOCUMENT_LOCK = 813874601


def protect_document_write(db):
    # Released automatically on commit, rollback or lost database connection.
    db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": DOCUMENT_LOCK})


def try_document_cleanup_lock(db) -> bool:
    return bool(db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": DOCUMENT_LOCK}))
