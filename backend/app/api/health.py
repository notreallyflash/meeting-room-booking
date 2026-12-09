"""Health checks.

- /health/live: liveness only. Answers as soon as the process can serve requests
  and never touches the database, so a hosting platform's frequent health checks
  (Render's) do not keep a scale-to-zero database (Neon's) awake.
- /health: also checks whether PostgreSQL can be reached, for people and diagnostics,
  and says in one word how Google Calendar sync is doing: "off", "ok" or "degraded"
  (app.calendar_sync.status). That word comes from what the sync worker last measured
  in this process: answering it does no database work of its own. Nothing more is
  public: no counts, booking ids, titles, people, errors or tokens. Operators read the
  detail in the worker's log line or with scripts/calendar_sync_status.py.
"""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import calendar_sync
from app.config import AppSettings
from app.db import get_session

router = APIRouter(tags=["health"])

# A stopped database can leave connection attempts hanging rather than failing.
DATABASE_CHECK_TIMEOUT_SECONDS = 2


class Liveness(BaseModel):
    status: Literal["ok"]


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]
    calendar_sync: Literal["off", "ok", "degraded"]


@router.get("/health/live")
async def liveness() -> Liveness:
    """The process is up and serving. Deliberately does no database work."""
    return Liveness(status="ok")


@router.get("/health")
async def health(
    session: Annotated[AsyncSession, Depends(get_session)], settings: AppSettings
) -> Health:
    sync = calendar_sync.status(settings.google_calendar_enabled)
    try:
        async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
            await session.execute(text("SELECT 1"))
    except Exception:
        return Health(status="ok", database="unavailable", calendar_sync=sync)
    return Health(status="ok", database="ok", calendar_sync=sync)
