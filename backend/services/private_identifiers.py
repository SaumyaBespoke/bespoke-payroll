"""Encrypt private employee data and maintain masked PDF fields."""

import os
import re

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

FIELDS = {
    "account_number": ("account_last_four", r"[0-9]{9,18}"),
    "pan_number": ("pan_last_four", r"[A-Z]{5}[0-9]{4}[A-Z]"),
    "uan_number": ("uan_last_four", r"[0-9]{12}"),
}


def cipher():
    try:
        return Fernet(os.environ["PAYROLL_DATA_ENCRYPTION_KEY"].encode())
    except (KeyError, ValueError) as exc:
        raise HTTPException(503, "Payroll identifier encryption is not configured") from exc


def normalize(field, value):
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    return value if re.fullmatch(FIELDS[field][1], value) else None


def set_identifier(employee, field, value):
    setattr(employee, field + "_encrypted", cipher().encrypt(value.encode()).decode() if value else None)
    setattr(employee, FIELDS[field][0], value[-4:] if value else None)


def read_identifiers(employee):
    result = {}
    for field in FIELDS:
        encrypted = getattr(employee, field + "_encrypted")
        try:
            result[field] = cipher().decrypt(encrypted.encode()).decode() if encrypted else None
        except InvalidToken as exc:
            raise HTTPException(503, "Unable to decrypt employee identifiers") from exc
    return result
