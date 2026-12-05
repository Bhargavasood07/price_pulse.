"""HMAC-SHA256 bearer token authentication for Admin-only endpoints."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

from fastapi import Header, HTTPException

ADMIN_USERNAME = os.getenv("PRICEPULSE_ADMIN_USER", "admin")
ADMIN_PIN = os.getenv("PRICEPULSE_ADMIN_PIN", "admin2026")
_AUTH_SECRET = os.getenv("PRICEPULSE_AUTH_SECRET", secrets.token_hex(32)).encode("utf-8")
_REVOKED_JTIS: set[str] = set()


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode(txt + pad)


def verify_admin_credentials(username: str, pin: str) -> bool:
    """Constant-time check of Admin username and PIN."""
    user_ok = hmac.compare_digest(username.strip(), ADMIN_USERNAME)
    pin_ok = hmac.compare_digest(pin.strip(), ADMIN_PIN)
    return user_ok and pin_ok


def issue_admin_token(username: str, ttl_seconds: int = 7200) -> dict[str, Any]:
    """Issue a signed HMAC-SHA256 bearer token valid only for the admin role."""
    now = int(time.time())
    payload = {
        "sub": username,
        "role": "admin",
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": secrets.token_hex(8),
    }
    body_b64 = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_AUTH_SECRET, body_b64.encode("ascii"), hashlib.sha256).digest()
    token = f"{body_b64}.{_b64_encode(sig)}"
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ttl_seconds,
        "admin_user": username,
    }


def verify_admin_token(token: str | None) -> dict[str, Any] | None:
    """Validate token signature, expiration, role, and revocation status."""
    if not token or "." not in token:
        return None
    try:
        body_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_AUTH_SECRET, body_b64.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64_decode(body_b64).decode("utf-8"))
        if payload.get("role") != "admin":
            return None
        if int(payload.get("exp", 0)) <= int(time.time()):
            return None
        if payload.get("jti") in _REVOKED_JTIS:
            return None
        return payload
    except Exception:
        return None


def revoke_admin_token(token: str | None) -> None:
    payload = verify_admin_token(token)
    if payload and payload.get("jti"):
        _REVOKED_JTIS.add(str(payload["jti"]))


def extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def require_admin(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """FastAPI dependency enforcing authenticated Admin Bearer token access."""
    token = extract_bearer_token(authorization)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Admin authentication required. Sign in with Admin credentials to access this endpoint.",
        )
    payload = verify_admin_token(token)
    if not payload:
        raise HTTPException(
            status_code=403,
            detail="Invalid, expired, or revoked Admin token.",
        )
    return payload
