"""Security utilities for admin authentication and CSRF protection."""

from __future__ import annotations

import hmac
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from passlib.context import CryptContext

from .config import get_settings


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class AdminAuth:
    """Utility class to manage admin authentication based on a shared password."""

    def __init__(self) -> None:
        settings = get_settings()
        self._password_hash = pwd_context.hash(settings.dashboard_password)

    def verify_password(self, password: str) -> bool:
        return pwd_context.verify(password, self._password_hash)


admin_auth = AdminAuth()


def require_admin_session(request: Request) -> None:
    if not request.session.get("admin_authenticated"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


def _get_session_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def issue_csrf_token(request: Request) -> str:
    return _get_session_csrf_token(request)


async def verify_csrf_form(request: Request) -> None:
    expected = _get_session_csrf_token(request)
    form = await request.form()
    provided: Optional[str] = form.get("csrf_token")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")


def verify_csrf_header(request: Request) -> None:
    expected = _get_session_csrf_token(request)
    provided = request.headers.get("x-csrf-token")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")


def require_admin_and_csrf(request: Request, _: None = Depends(require_admin_session)) -> None:
    verify_csrf_header(request)


