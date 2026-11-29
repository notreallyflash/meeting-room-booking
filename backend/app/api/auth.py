"""Authentication endpoints: login, logout and the current employee."""

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth import password_login, sessions
from app.auth.dependencies import CurrentEmployee
from app.auth.passwords import MAX_PASSWORD_LENGTH
from app.config import AppSettings
from app.db import DbSession

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str


@router.post("/login")
async def login(
    body: LoginRequest, response: Response, db: DbSession, settings: AppSettings
) -> EmployeeOut:
    employee = await password_login.authenticate(db, body.email, body.password)
    if employee is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    lifetime = timedelta(hours=settings.session_hours)
    token = await sessions.create_session(db, employee, lifetime)
    await db.commit()

    response.set_cookie(
        sessions.COOKIE_NAME,
        token,
        max_age=int(lifetime.total_seconds()),
        path="/",
        httponly=True,  # not readable by page scripts
        secure=settings.session_cookie_secure,
        samesite="lax",  # not sent on cross-site POSTs
    )
    return EmployeeOut.model_validate(employee)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    db: DbSession,
    settings: AppSettings,
    token: Annotated[
        str | None, Cookie(alias=sessions.COOKIE_NAME, include_in_schema=False)
    ] = None,
) -> None:
    """End the session on the server and clear the cookie. Safe to call when signed out."""
    if token:
        await sessions.revoke_session(db, token)
        await db.commit()
    response.delete_cookie(
        sessions.COOKIE_NAME,
        path="/",
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )


@router.get("/me")
async def me(employee: CurrentEmployee) -> EmployeeOut:
    return EmployeeOut.model_validate(employee)
