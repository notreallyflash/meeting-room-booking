"""FastAPI application entry point. Run with: uvicorn app.main:app --reload"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import calendar_sync
from app.api import admin, auth, availability, bookings, health, meetings, registration, rooms
from app.body_limit import RequestBodyLimitMiddleware
from app.config import get_settings
from app.db import database_tls_summary, get_sessionmaker
from app.frontend import install_frontend
from app.google_calendar import CalendarError, get_calendar_sync, load_oauth_client
from app.origin_check import OriginCheckMiddleware
from app.security_headers import SecurityHeadersMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Refuse to start the API without settings it cannot run safely without.

    Checked here, when the server starts, rather than when settings load, so that
    migrations and the seed script (which do not need it) still work without it.
    """
    settings = get_settings()
    if settings.login_throttle_hash_secret is None:
        raise RuntimeError(
            "LOGIN_THROTTLE_HASH_SECRET is not set. Add it to .env (see README, Login protection)."
        )
    # Registration either works for real, with verification emails, or is off.
    # There is no mode that skips sending the email.
    if settings.registration_enabled and (missing := settings.missing_registration_settings()):
        raise RuntimeError(
            "REGISTRATION_ENABLED=true needs these settings too: "
            f"{', '.join(missing)} (see README, Registration)."
        )
    # Google Calendar sync starts only with a usable client file, so a mistake shows
    # now rather than as "failed" on every booking. The error never quotes the file.
    if settings.google_calendar_enabled and settings.google_oauth_client_file is not None:
        try:
            load_oauth_client(settings.google_oauth_client_file)
        except CalendarError as error:
            raise RuntimeError(f"{error} (see README, Google Calendar).") from None
    # Through uvicorn's logger so it appears next to its start-up lines. Holds no
    # host, user, password or URL (see database_tls_summary).
    logger = logging.getLogger("uvicorn.error")
    logger.info(database_tls_summary(settings.database_url))
    logger.info(
        "Google Calendar sync: %s",
        "on (state stored; failed attempts retried by the background worker)"
        if settings.google_calendar_enabled
        else "off",
    )
    # Every API process runs one worker; database leases keep them from working on
    # the same booking at once (app.calendar_sync).
    worker = None
    calendar_sync.configure(
        verify_window_minutes=settings.google_calendar_verify_minutes,
        check_every_minutes=settings.google_calendar_check_minutes,
    )
    if settings.google_calendar_enabled:
        worker = asyncio.create_task(
            calendar_sync.worker(get_sessionmaker(), get_calendar_sync(settings))
        )
    try:
        yield
    finally:
        if worker is not None:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        # Attempts that outlived their requests finish (or time out) before shutdown;
        # any that cannot are taken up again once their lease expires.
        await calendar_sync.drain()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.api_docs_enabled
    app = FastAPI(
        title=f"{settings.room_name} booking API",
        version="0.1.0",
        lifespan=lifespan,
        # Off on a public deployment: then /docs, /redoc and /openapi.json do not exist.
        openapi_url="/openapi.json" if docs else None,
    )

    # Added first so it sits inside CORS: its 413/400 answers still get CORS headers.
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Outside CORS: a request from a foreign origin is refused before CORS, the body
    # limit or any handler, and gets no CORS headers.
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.cors_origins)
    # Added very last, so it wraps everything above: every response, including the
    # Origin check's 403 and the body limit's 413, gets the security headers.
    app.add_middleware(SecurityHeadersMiddleware, hsts_seconds=settings.hsts_seconds)

    api = APIRouter(prefix="/api/v1")
    api.include_router(health.router)
    api.include_router(auth.router)
    api.include_router(registration.router)
    api.include_router(availability.router)
    api.include_router(bookings.router)
    api.include_router(meetings.workspace_router)
    api.include_router(meetings.actions_router)
    api.include_router(meetings.employees_router)
    api.include_router(rooms.router)
    api.include_router(admin.router)
    app.include_router(api)

    # Hosted deployment: the built web app from the same origin (see app/frontend.py).
    if settings.frontend_dist_dir is not None:
        install_frontend(app.router, settings.frontend_dist_dir)
    return app


app = create_app()
