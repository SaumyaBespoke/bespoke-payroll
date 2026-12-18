"""Verify Google ID tokens issued for the Payroll web OAuth client."""

import os

from fastapi import HTTPException
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request
from google.oauth2 import id_token

REFUSED = "This Google account cannot sign in to Payroll"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


def google_email(token: str) -> str:
    audiences = [value.strip() for value in os.getenv("GOOGLE_OAUTH_CLIENT_IDS", "").split(",") if value.strip()]
    if not audiences:
        raise HTTPException(status_code=503, detail="Payroll Google sign-in is not configured")
    try:
        claims = id_token.verify_token(token, Request(), audience=audiences)
    except TransportError as exc:
        raise HTTPException(status_code=503, detail="Google sign-in is temporarily unavailable") from exc
    except (GoogleAuthError, ValueError) as exc:
        raise HTTPException(status_code=401, detail=REFUSED) from exc
    if claims.get("iss") not in GOOGLE_ISSUERS or claims.get("aud") not in audiences:
        raise HTTPException(status_code=401, detail=REFUSED)
    email = claims.get("email")
    if claims.get("email_verified") is not True or not claims.get("sub") or not isinstance(email, str):
        raise HTTPException(status_code=401, detail=REFUSED)
    email = email.strip().lower()
    if not 3 <= len(email) <= 254 or "@" not in email:
        raise HTTPException(status_code=401, detail=REFUSED)
    domains = {value.strip().lower() for value in os.getenv("GOOGLE_OAUTH_ALLOWED_DOMAINS", "").split(",") if value.strip()}
    hosted_domain = str(claims.get("hd") or "").strip().lower()
    if domains and hosted_domain not in domains:
        raise HTTPException(status_code=401, detail=REFUSED)
    return email
