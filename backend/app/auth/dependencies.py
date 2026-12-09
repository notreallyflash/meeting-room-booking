"""FastAPI dependencies for protecting routes."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status

from app.auth.sessions import COOKIE_NAME, get_session_employee
from app.db import DbSession
from app.models import Employee, EmployeeRole


async def get_current_employee(
    db: DbSession,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME, include_in_schema=False)] = None,
) -> Employee:
    employee = await get_session_employee(db, token) if token else None
    if employee is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return employee


# Add a parameter of this type to any route that requires a signed-in employee.
CurrentEmployee = Annotated[Employee, Depends(get_current_employee)]


async def get_current_admin(employee: CurrentEmployee) -> Employee:
    """The signed-in employee, only if they are an Office Administrator.

    The role comes from the employee row the session lookup has just read, on every
    request: a revoked role ends at the next request, and nothing about it is kept in
    the session or the cookie. 403 (not 404): the routes are no secret, the data is.
    """
    if employee.role != EmployeeRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Office Administrators only")
    return employee


# Every /api/v1/admin route takes this (tests/test_admin_api.py checks that none lacks it).
CurrentAdmin = Annotated[Employee, Depends(get_current_admin)]
