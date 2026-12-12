"""Authentication endpoints: login, logout and the current employee."""

import uuid
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.validators import NoNul
from app.auth import password_login, sessions, throttle
from app.auth.dependencies import CurrentEmployee
from app.auth.passwords import MAX_PASSWORD_LENGTH
from app.config import AppSettings
from app.db import DbSession

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=320), NoNul]
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str
    # "employee" or "admin": what the web app shows. The server checks it on every
    # admin request regardless (app.auth.dependencies.CurrentAdmin).
    role: Literal["employee", "admin"]


@router.post(
    "/login",
    responses={
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many failed attempts"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Too many sign-ins in progress"},
    },
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> EmployeeOut:
    # 1. Count the attempt (shared across processes) before any password hashing.
    ip = throttle.resolve_client_ip(request, settings)
    reservation = await throttle.reserve_attempt(db, settings, ip=ip, email=body.email)
    await db.commit()
    throttle.report_account_limit_crossed(reservation, ip)  # only once it is committed
    if reservation.throttled:
        # Same answer whether or not the email belongs to an employee.
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sign-in attempts. Please wait and try again.",
            headers={"Retry-After": str(reservation.retry_after)},
        )

    # 2. Check the password (bounded Argon2 concurrency, no connection held).
    gate = password_login.hash_gate(settings.login_hash_concurrency, settings.login_hash_queue)
    try:
        employee = await password_login.authenticate(db, body.email, body.password, gate)
    except password_login.HashingBusy:
        await throttle.refund_attempt(db, reservation)  # never tried
        await db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Too many sign-ins are in progress. Please try again in a moment.",
            headers={"Retry-After": "1"},
        ) from None
    if employee is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    # 3. Success: give the attempt back and start the session, while the employee
    #    row is still locked by authenticate().
    await throttle.refund_attempt(db, reservation)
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
