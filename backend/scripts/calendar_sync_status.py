"""Show where Google Calendar sync stands, in counts. Read-only; local databases only.

    cd backend
    .venv\\Scripts\\python scripts\\calendar_sync_status.py

What it shows (one read-only transaction, nothing written, nothing locked):
* rows by state (pending, synced, failed), and of the pending ones how many are due
  now, how many are waiting out a backoff, and how many have failed before;
* how long the oldest due work has waited;
* attempts in progress (leases held) and leases expired (a process stopped mid-attempt;
  another worker takes them over);
* how long ago an attempt last succeeded (from the stored rows, so across processes).

It shows counts and ages only: never booking ids, titles, names, emails, error text,
the URL or any part of it, credentials or tokens. (scripts/calendar_sync_retry.py
lists the failed booking ids, for an operator who is about to retry them.)

Which database: the same rules as scripts/calendar_sync_retry.py (the app's
DATABASE_URL, on this machine only, never port 5432, at a revision whose
calendar_sync table is known).

Exit status: 0 nothing needs attention, 1 needs attention (a failed row, due work
waiting over 15 minutes, or an expired lease), 2 refused, 3 error.
"""

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
for path in (BACKEND, SCRIPTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from calendar_sync_retry import (  # noqa: E402
    CONNECT_TIMEOUT_SECONDS,
    KNOWN_REVISIONS,
    Refused,
    check_target_url,
    load_database_url,
)
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

EXIT_OK, EXIT_ATTENTION, EXIT_REFUSED, EXIT_ERROR = 0, 1, 2, 3
# As app.calendar_sync.OLDEST_DUE_LIMIT_SECONDS (not imported: no app settings needed).
OLDEST_DUE_LIMIT_SECONDS = 15 * 60

_COUNTS = text(
    """
    SELECT count(*) FILTER (WHERE state = 'pending') AS pending,
           count(*) FILTER (WHERE state = 'pending' AND next_attempt_at <= now()) AS due,
           count(*) FILTER (WHERE state = 'pending' AND next_attempt_at > now()) AS backoff,
           count(*) FILTER (WHERE state = 'pending' AND attempts > 0) AS retrying,
           count(*) FILTER (WHERE state = 'synced') AS synced,
           count(*) FILTER (WHERE state = 'failed') AS failed,
           count(*) FILTER (WHERE lease_expires_at > now()) AS leased,
           count(*) FILTER (WHERE lease_expires_at <= now()) AS expired,
           extract(epoch FROM now() - min(next_attempt_at)
               FILTER (WHERE state = 'pending' AND next_attempt_at <= now())) AS oldest_due,
           extract(epoch FROM now() - max(last_attempt_at)
               FILTER (WHERE state = 'synced')) AS last_success
      FROM calendar_sync
    """
)


def _age(seconds: float | None) -> str:
    if seconds is None:
        return "none"
    seconds = int(seconds)
    if seconds < 120:
        return f"{seconds}s"
    if seconds < 7200:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h"


async def run(engine: AsyncEngine, *, out: Callable[[str], None] = print) -> int:
    try:
        async with engine.connect() as conn, conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            revision = await conn.scalar(
                text(
                    "SELECT CASE WHEN to_regclass('public.alembic_version') IS NULL THEN NULL"
                    " ELSE (SELECT string_agg(version_num, ',') FROM alembic_version) END"
                )
            )
            if revision not in KNOWN_REVISIONS:
                raise Refused(
                    f"Alembic revision is {revision or 'none'}, not one of "
                    f"{', '.join(KNOWN_REVISIONS)}"
                )
            c = (await conn.execute(_COUNTS)).one()
    except Refused as refused:
        out(f"STOP  {refused}. Nothing was read.")
        return EXIT_REFUSED
    except Exception as exc:  # never the message: driver errors can quote connection details
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        out(f"FAILED  {type(exc).__name__}{f' (SQLSTATE {code})' if code else ''}.")
        return EXIT_ERROR

    attention = []
    if c.failed:
        attention.append(f"{c.failed} failed (scripts/calendar_sync_retry.py --all-failed)")
    if c.oldest_due is not None and c.oldest_due > OLDEST_DUE_LIMIT_SECONDS:
        attention.append("due work has waited over 15 minutes (is a worker running?)")
    if c.expired:
        attention.append(f"{c.expired} expired lease(s) (a process stopped mid-attempt)")

    out(f"calendar sync at revision {revision}")
    out(
        f"  pending  {c.pending} (due now {c.due}, in backoff {c.backoff},"
        f" failed before {c.retrying})"
    )
    out(f"  synced   {c.synced}")
    out(f"  failed   {c.failed}")
    out(f"  in progress {c.leased}, expired leases {c.expired}")
    out(f"  oldest due work waiting: {_age(c.oldest_due)}")
    out(f"  last successful attempt: {_age(c.last_success)} ago")
    if attention:
        for item in attention:
            out(f"ATTENTION  {item}")
        return EXIT_ATTENTION
    out("OK  nothing needs attention")
    return EXIT_OK


async def _run_local(url: str) -> int:
    engine = create_async_engine(
        url, poolclass=NullPool, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )
    try:
        return await run(engine)
    finally:
        await engine.dispose()


def main() -> int:
    try:
        url = load_database_url()
    except Exception as exc:
        print(f"STOP  the backend settings could not be loaded ({type(exc).__name__}).")
        return EXIT_REFUSED
    try:
        check_target_url(url)
    except Refused as refused:
        print(f"STOP  {refused}. Nothing was done; nothing was connected to.")
        return EXIT_REFUSED
    return asyncio.run(_run_local(url))


if __name__ == "__main__":
    sys.exit(main())
