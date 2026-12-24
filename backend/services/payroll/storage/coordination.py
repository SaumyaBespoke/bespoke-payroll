"""Coordinate PDF generation and orphan cleanup across Payroll processes."""

from contextlib import contextmanager, nullcontext
from sqlalchemy import text
from sqlalchemy.engine import Connection
from fastapi import HTTPException


DOCUMENT_LOCK = 813874601


def protect_document_write(db):
    # Released automatically on commit, rollback or lost database connection.
    db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": DOCUMENT_LOCK})


def try_document_cleanup_lock(db) -> bool:
    return bool(db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": DOCUMENT_LOCK}))


@contextmanager
def claim_session_lock(db, key, *, protect_documents=False):
    """Hold a process-coordination lock without keeping a transaction open."""
    bind = db.get_bind()
    owns_connection = not isinstance(bind, Connection)
    connection_scope = bind.connect() if owns_connection else nullcontext(bind)
    with connection_scope as connection:
        values = {"key": str(key), "document": DOCUMENT_LOCK}
        acquired = connection.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"), values)
        document_locked = False
        try:
            if acquired and protect_documents:
                connection.execute(text("SELECT pg_advisory_lock_shared(:document)"), values)
                document_locked = True
            if owns_connection:
                connection.commit()
            yield acquired
        finally:
            if acquired:
                try:
                    if owns_connection and connection.in_transaction():
                        connection.rollback()
                    if document_locked:
                        connection.execute(text("SELECT pg_advisory_unlock_shared(:document)"), values)
                    connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), values)
                    if owns_connection:
                        connection.commit()
                except Exception:
                    if owns_connection:
                        # Discard the connection rather than return a session
                        # with an unknown advisory lock state to the pool.
                        connection.invalidate()
                    raise


@contextmanager
def protect_generation(db, run_code):
    # These session locks survive individual draft commits.
    with claim_session_lock(db, run_code, protect_documents=True) as acquired:
        if not acquired:
            raise HTTPException(409, "Payslip generation is already in progress for this month")
        yield


def generation_in_progress(db, run_code):
    # Inspect PostgreSQL's advisory lock view without acquiring the lock.
    return bool(db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_locks
            WHERE locktype = 'advisory' AND granted AND objsubid = 1
            AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
            AND classid::bigint = ((hashtextextended(:run, 0) >> 32) & 4294967295)
            AND objid::bigint = (hashtextextended(:run, 0) & 4294967295)
        )
    """), {"run": str(run_code)}))
