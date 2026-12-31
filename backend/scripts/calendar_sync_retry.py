"""Retry failed Google Calendar syncs in bulk. Operator tool; local databases only.

    cd backend
    .venv\\Scripts\\python scripts\\calendar_sync_retry.py --all-failed            # dry run
    .venv\\Scripts\\python scripts\\calendar_sync_retry.py --all-failed --apply    # requeue
    .venv\\Scripts\\python scripts\\calendar_sync_retry.py --booking-id ID [--booking-id ID] --apply

What it does
* Only one change, and only to rows in state "failed": they become "pending" again,
  due now, with attempts 0 and revision + 1. Nothing else is written. desired is not
  changed (it follows the booking's status), last_error is kept until the next attempt
  replaces it, and leases are never taken or touched. No other state can be set: there
  is no option to mark anything synced, failed or deleted.
* The revision goes up for the same reason as a manual retry in the app (F5): an
  attempt that started on the old revision can never record its result over this
  fresh start.
* Selection: --booking-id (repeatable, at most 500) or --all-failed with --limit
  (default 50, at most 500), oldest failure first.
* Dry run by default: a read-only transaction that shows what would be requeued.
  --apply locks the chosen rows with FOR UPDATE SKIP LOCKED, so a row a worker or a
  request is writing at that moment is skipped (reported, never waited for), then
  updates exactly those rows in one transaction: all of them, or none on any error.
* No Google calls and no Google credentials: the running workers pick the rows up at
  their next poll (within about 18 seconds).

Which database
* The app's own DATABASE_URL (backend settings, .env), and only if it is
  postgresql+asyncpg on this machine (loopback), with no host or port override in its
  query, and not port 5432. Anything else, Neon and Render included, is refused before
  connecting. Running it against production is a separate, owner-approved step that
  this version does not offer.
* Once connected: the Alembic revision must be one whose calendar_sync table this
  script knows (0009 to 0013).

Output: counts and booking ids only (UUIDs). Never titles, names, emails, error text,
the URL or any part of it, credentials or tokens.

Exit status: 0 done (or dry run with work to do), 1 nothing to do, 2 refused (target
or preflight), 3 error (rolled back, nothing written), 130 interrupted.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from tests.db_safety import LOOPBACK, _endpoints  # noqa: E402

EXIT_OK, EXIT_NOTHING, EXIT_REFUSED, EXIT_ERROR, EXIT_INTERRUPTED = 0, 1, 2, 3, 130
DEFAULT_LIMIT = 50
MAX_ROWS = 500
CONNECT_TIMEOUT_SECONDS = 10
# Revisions whose calendar_sync table this script was written against.
# 0013 (meeting workspaces) adds two tables and leaves calendar_sync as it was.
KNOWN_REVISIONS = ("0009", "0010", "0011", "0012", "0013")
# Never this port, whatever the database: another system's database lives there.
FORBIDDEN_PORT = 5432


class Refused(Exception):
    """The target or the database is not one this script may change."""


# --- Target checks (before connecting) -------------------------------------------------


def check_target_url(url: str) -> None:
    """Raise Refused unless url is a local PostgreSQL database. Messages name the rule,
    never the URL (it holds the password)."""
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise Refused("DATABASE_URL is not a valid URL") from exc
    if parsed.drivername != "postgresql+asyncpg":
        raise Refused("DATABASE_URL must use postgresql+asyncpg")
    if "host" in parsed.query or "port" in parsed.query:
        raise Refused("DATABASE_URL must not override the host or port in its query string")
    if parsed.port is None:
        raise Refused("DATABASE_URL must name its port")
    if parsed.port == FORBIDDEN_PORT:
        raise Refused(f"port {FORBIDDEN_PORT} is never used by this script")
    if _endpoints(parsed) != frozenset({(LOOPBACK, parsed.port)}):
        raise Refused("DATABASE_URL must point at this machine (loopback) only")


# --- Selection ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Selection:
    booking_ids: tuple[uuid.UUID, ...] = ()  # empty: --all-failed
    limit: int = DEFAULT_LIMIT

    def __post_init__(self) -> None:
        if len(self.booking_ids) > MAX_ROWS:
            raise ValueError(f"at most {MAX_ROWS} booking ids")
        if not 1 <= self.limit <= MAX_ROWS:
            raise ValueError(f"the limit must be between 1 and {MAX_ROWS}")


@dataclass
class Report:
    chosen: list[tuple[uuid.UUID, int]] = field(default_factory=list)  # (id, revision now)
    not_found: list[uuid.UUID] = field(default_factory=list)
    not_failed: list[tuple[uuid.UUID, str]] = field(default_factory=list)  # (id, state)
    leased: list[uuid.UUID] = field(default_factory=list)
    locked: list[uuid.UUID] = field(default_factory=list)
    failed_left: int = 0  # --all-failed: failed rows not chosen (beyond the limit, or locked)


_FAILED = "state = 'failed' AND lease_token IS NULL"


async def _choose(conn: AsyncConnection, selection: Selection, *, lock: bool) -> Report:
    report = Report()
    lock_clause = " FOR UPDATE SKIP LOCKED" if lock else ""
    if selection.booking_ids:
        ids = list(dict.fromkeys(selection.booking_ids))  # once each, in the order given
        rows = await conn.execute(
            text(
                f"SELECT booking_id, revision FROM calendar_sync"
                f" WHERE booking_id = ANY(:ids) AND {_FAILED}{lock_clause}"
            ),
            {"ids": ids},
        )
        chosen = {row.booking_id: row.revision for row in rows}
        known = {
            row.booking_id: row
            for row in await conn.execute(
                text(
                    "SELECT booking_id, state, lease_token IS NOT NULL AS leased"
                    " FROM calendar_sync WHERE booking_id = ANY(:ids)"
                ),
                {"ids": ids},
            )
        }
        for booking_id in ids:
            row = known.get(booking_id)
            if booking_id in chosen:
                report.chosen.append((booking_id, chosen[booking_id]))
            elif row is None:
                report.not_found.append(booking_id)
            elif row.state != "failed":
                report.not_failed.append((booking_id, row.state))
            elif row.leased:
                report.leased.append(booking_id)
            else:
                report.locked.append(booking_id)  # being written right now: skipped
        return report

    rows = await conn.execute(
        text(
            f"SELECT booking_id, revision FROM calendar_sync WHERE {_FAILED}"
            f" ORDER BY last_attempt_at NULLS FIRST, booking_id LIMIT :limit{lock_clause}"
        ),
        {"limit": selection.limit},
    )
    report.chosen = [(row.booking_id, row.revision) for row in rows]
    total = await conn.scalar(text(f"SELECT count(*) FROM calendar_sync WHERE {_FAILED}"))
    report.failed_left = int(total or 0) - len(report.chosen)
    return report


async def _requeue(conn: AsyncConnection, chosen: Sequence[tuple[uuid.UUID, int]]) -> None:
    """The one write: exactly the chosen rows, each still failed at the revision read."""
    ids = [booking_id for booking_id, _ in chosen]
    rows = await conn.execute(
        text(
            "UPDATE calendar_sync SET state = 'pending', revision = revision + 1,"
            " attempts = 0, next_attempt_at = now(), updated_at = now()"
            f" WHERE booking_id = ANY(:ids) AND {_FAILED}"
            " RETURNING booking_id, revision"
        ),
        {"ids": ids},
    )
    after = {row.booking_id: row.revision for row in rows}
    expected = {booking_id: revision + 1 for booking_id, revision in chosen}
    if after != expected:  # cannot happen while the rows are locked; never committed if so
        raise RuntimeError("the requeued rows did not match the rows chosen")


# --- Running ------------------------------------------------------------------------------


async def run(
    engine: AsyncEngine,
    selection: Selection,
    *,
    apply: bool,
    out: Callable[[str], None] = print,
) -> int:
    """Preflight, choose and (with apply) requeue, all in one transaction."""
    run_id = uuid.uuid4().hex[:8]
    mode = "APPLY" if apply else "DRY RUN (nothing is written)"
    what = (
        f"{len(set(selection.booking_ids))} booking id(s)"
        if selection.booking_ids
        else f"all failed, at most {selection.limit}"
    )
    out(f"calendar sync retry {run_id}: {mode}; selection: {what}")
    try:
        async with engine.connect() as conn, conn.begin():
            if not apply:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
            # Never wait long on anyone: a lock is skipped, not waited for, but DDL could hold one.
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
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
            out(f"  PASS  Alembic revision {revision}")
            report = await _choose(conn, selection, lock=apply)
            if apply and report.chosen:
                await _requeue(conn, report.chosen)
    except Refused as refused:
        out(f"STOP  {refused}. Nothing was written.")
        return EXIT_REFUSED
    except Exception as exc:  # never the message: driver errors can quote connection details
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        out(f"FAILED  {type(exc).__name__}{f' (SQLSTATE {code})' if code else ''}.")
        out("        The transaction was rolled back: nothing was written.")
        return EXIT_ERROR

    verb = "requeued" if apply else "would requeue"
    for booking_id, revision in report.chosen:
        out(f"  {booking_id}: {verb} (revision {revision} -> {revision + 1})")
    for booking_id in report.not_found:
        out(f"  {booking_id}: skipped, no sync record")
    for booking_id, state in report.not_failed:
        out(f"  {booking_id}: skipped, not failed (state {state})")
    for booking_id in report.leased:
        out(f"  {booking_id}: skipped, an attempt holds it")
    for booking_id in report.locked:
        out(f"  {booking_id}: skipped, locked by another transaction; run again later")
    if report.failed_left:
        out(f"  {report.failed_left} other failed row(s) not chosen (beyond the limit, or locked)")
    skipped = len(report.not_found) + len(report.not_failed) + len(report.leased)
    out(
        f"{'DONE' if apply else 'DRY RUN'}  {verb}={len(report.chosen)}"
        f" skipped={skipped + len(report.locked)} (locked={len(report.locked)})"
        + ("" if apply or not report.chosen else ". Run again with --apply to requeue.")
    )
    return EXIT_OK if report.chosen else EXIT_NOTHING


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Requeue failed Google Calendar syncs (local databases only; dry run "
        "unless --apply)."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--booking-id",
        action="append",
        type=uuid.UUID,
        metavar="ID",
        help=f"a booking to retry if its sync failed (repeatable, at most {MAX_ROWS})",
    )
    target.add_argument(
        "--all-failed", action="store_true", help="every failed booking, oldest failure first"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"with --all-failed: at most this many (default {DEFAULT_LIMIT}, max {MAX_ROWS})",
    )
    parser.add_argument("--apply", action="store_true", help="requeue (default: dry run)")
    args = parser.parse_args(argv)
    if args.booking_id and args.limit != DEFAULT_LIMIT:
        parser.error("--limit goes with --all-failed")
    try:
        args.selection = Selection(tuple(args.booking_id or ()), args.limit)
    except ValueError as error:
        parser.error(str(error))
    return args


async def _run_local(url: str, selection: Selection, apply: bool) -> int:
    engine = create_async_engine(
        url, poolclass=NullPool, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )
    try:
        return await run(engine, selection, apply=apply)
    finally:
        await engine.dispose()


def load_database_url() -> str:
    from app.config import get_settings

    return get_settings().database_url


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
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
    try:
        return asyncio.run(_run_local(url, args.selection, args.apply))
    except KeyboardInterrupt:
        print("\nInterrupted. The transaction was not committed: nothing was written.")
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
