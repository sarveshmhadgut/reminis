import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response

ROOT: Path = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.logger import logging

SESSION_COOKIE_NAME: str = "reminis_session"
SESSION_TTL_SECONDS: int = 60 * 60 * 24 * 7  # 7 days
_USER_ID_PATTERN: re.Pattern[str] = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")
_EPHEMERAL_SECRET: bytes = secrets.token_bytes(32)
_WARNED_EPHEMERAL: bool = False


def _is_production() -> bool:
    """Returns True when APP_ENV is configured for production."""
    return os.getenv("APP_ENV", "").strip().lower() == "production"


def _get_auth_secret() -> bytes:
    """Returns the HMAC signing secret from REMINIS_AUTH_SECRET or a process-local fallback."""
    global _WARNED_EPHEMERAL
    env_secret: str = os.getenv("REMINIS_AUTH_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    if _is_production():
        raise RuntimeError("REMINIS_AUTH_SECRET must be set when APP_ENV=production.")
    if not _WARNED_EPHEMERAL:
        logging.info("REMINIS_AUTH_SECRET is not set; using ephemeral process-local signing key.")
        _WARNED_EPHEMERAL = True
    return _EPHEMERAL_SECRET


def validate_user_id(user_id: str) -> str:
    """Validates and normalizes a user identifier."""
    cleaned: str = user_id.strip()
    if not _USER_ID_PATTERN.fullmatch(cleaned):
        raise ValueError("Invalid user_id format. Must be 1-64 alphanumeric, '.', '_', or '-' characters.")
    return cleaned


def _b64url_encode(data: bytes) -> str:
    """Encodes bytes using URL-safe base64 without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    """Decodes URL-safe base64 without padding."""
    padding: str = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(f"{data}{padding}".encode("ascii"))


def create_session_token(user_id: str, ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    """Creates an HMAC-SHA256 signed session token for the given user_id."""
    safe_user_id: str = validate_user_id(user_id)
    payload: dict[str, Any] = {
        "sub": safe_user_id,
        "exp": int(time.time()) + ttl_seconds,
    }
    payload_bytes: bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64: str = _b64url_encode(payload_bytes)
    sig: bytes = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_session_token(token: str) -> str:
    """Verifies an HMAC-SHA256 signed session token and returns the authenticated user_id."""
    if not token or "." not in token:
        raise ValueError("Malformed session token.")

    parts: list[str] = token.split(".", 1)
    if len(parts) != 2:
        raise ValueError("Malformed session token.")

    payload_b64, sig_b64 = parts
    expected_sig: bytes = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        provided_sig: bytes = _b64url_decode(sig_b64)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError("Invalid token signature encoding.") from exc

    if not hmac.compare_digest(expected_sig, provided_sig):
        raise ValueError("Invalid token signature.")

    try:
        payload: Any = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid token payload.") from exc

    if not isinstance(payload, dict):
        raise ValueError("Invalid token payload structure.")

    exp: Any = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise ValueError("Session token has expired.")

    sub: Any = payload.get("sub")
    if not isinstance(sub, str):
        raise ValueError("Missing subject in session token.")

    return validate_user_id(sub)


def set_session_cookie(response: Response, token: str) -> None:
    """Attaches an HttpOnly signed session cookie to the response."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_is_production(),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Clears the session cookie from the response."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=_is_production(),
        path="/",
    )


def get_current_user_id(request: Request) -> str:
    """FastAPI dependency that authenticates requests via Bearer token or session cookie."""
    token: str = ""
    auth_header: str = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.removeprefix("Bearer ").strip()
    elif SESSION_COOKIE_NAME in request.cookies:
        token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()

    if not token:
        raise HTTPException(status_code=401, detail="Authentication required.")

    try:
        return verify_session_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc


__all__: list[str] = [
    "SESSION_COOKIE_NAME",
    "SESSION_TTL_SECONDS",
    "clear_session_cookie",
    "create_session_token",
    "get_current_user_id",
    "set_session_cookie",
    "validate_user_id",
    "verify_session_token",
]
