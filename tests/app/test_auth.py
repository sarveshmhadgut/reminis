import base64
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Response

from app.auth import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    create_session_token,
    get_current_user_id,
    set_session_cookie,
    validate_user_id,
    verify_session_token,
)


def test_validate_user_id_valid_and_trimmed() -> None:
    """validate_user_id strips surrounding whitespace and accepts valid identifiers."""
    assert validate_user_id("  user_1.test-ok  ") == "user_1.test-ok"


@pytest.mark.parametrize("bad_id", ["", "   ", "user@example.com", "user/1", "a" * 65])
def test_validate_user_id_rejects_invalid(bad_id: str) -> None:
    """validate_user_id raises ValueError for empty, overlong, or disallowed characters."""
    with pytest.raises(ValueError, match="Invalid user_id format"):
        validate_user_id(bad_id)


def test_create_and_verify_session_token_roundtrip() -> None:
    """create_session_token produces a token verified back to the original user_id."""
    token: str = create_session_token("user_42")
    assert verify_session_token(token) == "user_42"


def test_verify_session_token_rejects_tampered_signature() -> None:
    """verify_session_token rejects tokens whose signature has been altered."""
    token: str = create_session_token("user_42")
    payload_b64, sig_b64 = token.split(".", 1)
    flipped_char: str = "A" if sig_b64[0] != "A" else "B"
    tampered: str = f"{payload_b64}.{flipped_char}{sig_b64[1:]}"
    with pytest.raises(ValueError, match="Invalid token signature"):
        verify_session_token(tampered)


def test_verify_session_token_rejects_expired_token() -> None:
    """verify_session_token rejects tokens past their expiration timestamp."""
    token: str = create_session_token("user_42", ttl_seconds=-10)
    with pytest.raises(ValueError, match="expired"):
        verify_session_token(token)


@pytest.mark.parametrize("bad_token", ["", "nodot", "a.!!!", f"{base64.urlsafe_b64encode(b'[]').decode()}.sig"])
def test_verify_session_token_rejects_malformed(bad_token: str) -> None:
    """verify_session_token rejects malformed, non-base64, or invalid tokens."""
    with pytest.raises(ValueError):
        verify_session_token(bad_token)


def test_get_current_user_id_from_bearer_and_cookie() -> None:
    """get_current_user_id authenticates both Bearer headers and session cookies."""
    token: str = create_session_token("user_auth")

    bearer_req = MagicMock()
    bearer_req.headers = {"Authorization": f"Bearer {token}"}
    bearer_req.cookies = {}
    assert get_current_user_id(bearer_req) == "user_auth"

    cookie_req = MagicMock()
    cookie_req.headers = {}
    cookie_req.cookies = {SESSION_COOKIE_NAME: token}
    assert get_current_user_id(cookie_req) == "user_auth"


def test_get_current_user_id_missing_or_invalid_raises_401() -> None:
    """get_current_user_id raises HTTP 401 when credentials are missing or invalid."""
    empty_req = MagicMock()
    empty_req.headers = {}
    empty_req.cookies = {}
    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(empty_req)
    assert exc_info.value.status_code == 401

    bad_req = MagicMock()
    bad_req.headers = {"Authorization": "Bearer invalid.token"}
    bad_req.cookies = {}
    with pytest.raises(HTTPException) as bad_exc:
        get_current_user_id(bad_req)
    assert bad_exc.value.status_code == 401


def test_set_and_clear_session_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    """set_session_cookie enforces HttpOnly/SameSite=Lax and respects APP_ENV=production."""
    monkeypatch.setenv("APP_ENV", "production")
    response = Response()
    set_session_cookie(response, "tok")
    set_cookie_header: str = response.headers.get("set-cookie", "").lower()
    assert SESSION_COOKIE_NAME in set_cookie_header
    assert "httponly" in set_cookie_header
    assert "samesite=lax" in set_cookie_header
    assert "secure" in set_cookie_header

    clear_response = Response()
    clear_session_cookie(clear_response)
    clear_cookie_header: str = clear_response.headers.get("set-cookie", "").lower()
    assert SESSION_COOKIE_NAME in clear_cookie_header
    assert "httponly" in clear_cookie_header
    assert "samesite=lax" in clear_cookie_header
    assert "secure" in clear_cookie_header


def test_production_requires_reminis_auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """create_session_token fails closed in production when REMINIS_AUTH_SECRET is unset."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("REMINIS_AUTH_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="REMINIS_AUTH_SECRET"):
        create_session_token("user_prod")
