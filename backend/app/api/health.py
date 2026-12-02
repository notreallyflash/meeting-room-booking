"""Health checks.

- /health/live: liveness only. Answers as soon as the process can serve requests
  and never touches the database, so a hosting platform's frequent health checks
  (Render's) do not keep a scale-to-zero database (Neon's) awake.
- /health: also checks whether PostgreSQL can be reached, for people and diagnostics.
"""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session

router = APIRouter(tags=["health"])

# A stopped database can leave connection attempts hanging rather than failing.
DATABASE_CHECK_TIMEOUT_SECONDS = 2


class Liveness(BaseModel):
    status: Literal["ok"]


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]


@router.get("/health/live")
async def liveness() -> Liveness:
    """The process is up and serving. Deliberately does no database work."""
    return Liveness(status="ok")


@router.get("/health")
async def health(session: Annotated[AsyncSession, Depends(get_session)]) -> Health:
    try:
        async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
            await session.execute(text("SELECT 1"))
    except Exception:
        return Health(status="ok", database="unavailable")
    return Health(status="ok", database="ok")
