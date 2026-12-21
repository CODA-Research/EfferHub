"""Authentication routes for admin dashboard."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..security import admin_auth, issue_csrf_token, require_admin_session


router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str


@router.post("/login")
async def login(request: Request, payload: LoginRequest) -> JSONResponse:
    if not admin_auth.verify_password(payload.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    request.session["admin_authenticated"] = True
    token = issue_csrf_token(request)
    return JSONResponse({"authenticated": True, "csrf_token": token})


@router.post("/logout")
async def logout(request: Request) -> JSONResponse:
    require_admin_session(request)
    request.session.clear()
    return JSONResponse({"authenticated": False})


