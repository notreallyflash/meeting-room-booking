"""Health check: confirms the API is up and whether it can reach PostgreSQL."""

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


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]


@router.get("/health")
async def health(session: Annotated[AsyncSession, Depends(get_session)]) -> Health:
    try:
        async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
            await session.execute(text("SELECT 1"))
    except Exception:
        return Health(status="ok", database="unavailable")
    return Health(status="ok", database="ok")
