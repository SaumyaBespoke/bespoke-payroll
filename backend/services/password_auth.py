"""Password hashing and shared, database-backed staff login throttling."""

import hashlib
import hmac
import math
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from models.user import PayrollLoginThrottle
from services.password_policy import MIN_PASSWORD_LENGTH as PASSWORD_MIN_LENGTH, MAX_PASSWORD_LENGTH as PASSWORD_MAX_LENGTH

ITERATIONS = 600_000
EMAIL_LIMIT = 5
EMAIL_WINDOW = 900
SOURCE_LIMIT = 600
SOURCE_WINDOW = 60


def hash_password(password: str) -> str:
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must be {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters")
    salt = secrets.token_bytes(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${result.hex()}"


_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def verify_password(password: str, stored: str | None) -> bool:
    try:
        algorithm, iterations, salt, expected = (stored or _DUMMY_HASH).split("$")
        if algorithm != "pbkdf2_sha256" or int(iterations) != ITERATIONS:
            return False
        result = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
        return stored is not None and hmac.compare_digest(result, bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False


def _key(scope: str, value: str) -> str:
    return scope + ":" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _bucket(db, key: str, window: int):
    now = datetime.now(timezone.utc)
    db.execute(insert(PayrollLoginThrottle).values(
        key=key, attempts=0, expires_at=now + timedelta(seconds=window),
    ).on_conflict_do_nothing(index_elements=["key"]))
    bucket = db.scalar(select(PayrollLoginThrottle).where(
        PayrollLoginThrottle.key == key
    ).with_for_update())
    if bucket.expires_at <= now:
        bucket.attempts = 0
        bucket.expires_at = now + timedelta(seconds=window)
    return bucket, now


def _check_limit(bucket, now, limit):
    if bucket.attempts >= limit:
        retry = max(1, math.ceil((bucket.expires_at - now).total_seconds()))
        raise HTTPException(429, "Too many sign-in attempts. Please try again later.",
                            headers={"Retry-After": str(retry)})


def check_login_source(db, source: str):
    # Expired counters are discarded in bounded batches, even with several workers.
    now = datetime.now(timezone.utc)
    expired = select(PayrollLoginThrottle.key).where(
        PayrollLoginThrottle.expires_at <= now
    ).limit(100).with_for_update(skip_locked=True)
    db.execute(delete(PayrollLoginThrottle).where(PayrollLoginThrottle.key.in_(expired)))
    bucket, now = _bucket(db, _key("source", source), SOURCE_WINDOW)
    _check_limit(bucket, now, SOURCE_LIMIT)
    bucket.attempts += 1
    db.commit()


def lock_email_attempt(db, email: str):
    bucket, now = _bucket(db, _key("email", email), EMAIL_WINDOW)
    _check_limit(bucket, now, EMAIL_LIMIT)
    return bucket
