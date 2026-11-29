"""FastAPI dependencies for protecting routes."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status

from app.auth.sessions import COOKIE_NAME, get_session_employee
from app.db import DbSession
from app.models import Employee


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
