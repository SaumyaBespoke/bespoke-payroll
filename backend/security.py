"""Separate staff authentication and trusted Nucleus service authentication."""

import os
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database import get_db
from models.user import nc_user

PAYROLL_ADMIN_ACCESS_LEVEL = 4
ORGANIZATION_ADMIN = 3
STAFF_ROLES = (PAYROLL_ADMIN_ACCESS_LEVEL, ORGANIZATION_ADMIN)
TOKEN_ISSUER = "bespoke-payroll"
TOKEN_AUDIENCE = "bespoke-payroll-staff"
staff_bearer = HTTPBearer(scheme_name="PayrollStaffToken", auto_error=False)


def jwt_secret() -> str:
    key = os.getenv("PAYROLL_JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise HTTPException(status_code=503, detail="Staff authentication is unavailable")
    return key


def issue_staff_token(user_id: UUID, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": str(user_id), "iss": TOKEN_ISSUER, "aud": TOKEN_AUDIENCE, "tv": token_version,
         "iat": now, "exp": now + timedelta(minutes=30)},
        jwt_secret(),
        algorithm="HS256",
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(staff_bearer)],
) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Staff bearer token required")
    try:
        claims = jwt.decode(credentials.credentials, jwt_secret(), algorithms=["HS256"],
                            audience=TOKEN_AUDIENCE, issuer=TOKEN_ISSUER,
                            options={"require": ["sub", "iat", "exp"]})
        version = claims.get("tv", 0)
        if type(version) is not int or version < 0:
            raise ValueError("Invalid token version")
        return {"member_id": UUID(claims["sub"]), "token_version": version}
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid staff token") from exc


def get_request_user(current_user: dict, db: Session, *, lock: bool = False) -> nc_user:
    user = db.get(nc_user, current_user["member_id"], with_for_update=lock, populate_existing=lock)
    if user is None or user.deleted or user.status != 1:
        raise HTTPException(status_code=403, detail="Inactive or unknown account")
    if current_user.get("token_version", 0) != user.token_version:
        raise HTTPException(status_code=401, detail="Staff session has been revoked")
    return user


def require_roles(current_user: dict, db: Session, roles: tuple[int, ...]) -> nc_user:
    user = get_request_user(current_user, db)
    if user.accessLevel not in roles:
        raise HTTPException(status_code=403, detail="This role cannot perform the requested payroll operation")
    return user
