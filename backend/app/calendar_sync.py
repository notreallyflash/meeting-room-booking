"""Google Calendar sync state, retries and recovery: design G1.5.

What is stored
    One calendar_sync row per booking that sync has touched (app.models.CalendarSyncRecord).
    It is written in the SAME transaction as the booking change it follows: a new
    booking gets desired="present", a cancellation sets desired="absent". So once a
    booking change is committed, the work it implies is recorded too, even if the
    process stops a moment later.

Who does the work, and only one at a time
    Every attempt first takes a lease on the row in PostgreSQL: an UPDATE that sets
    lease_token and lease_expires_at only where no unexpired lease exists. The row
    lock makes that UPDATE atomic, so of any number of processes, workers or requests
    racing for the same row, exactly one gets it. Background workers pick their rows
    with FOR UPDATE SKIP LOCKED, so they never wait for each other. Outcomes are
    written only "WHERE lease_token = mine": a process whose lease was taken over
    writes nothing. No in-process lock is involved anywhere.

    A lease lasts LEASE_SECONDS, far longer than an attempt can take (every Google
    request has an 8-second timeout, and an attempt makes at most four). If a process
    stops or hangs mid-attempt, its lease expires and the row is taken up again.

Revisions
    revision goes up whenever desired changes, and on every manual retry. An attempt
    remembers the revision it started on; if a cancellation (or a manual retry) lands
    while an attempt is running, that attempt's result is not recorded: the row stays
    pending with the newer request's fresh attempt count, and is due at once.

Waking the worker
    A superseded attempt leaves its row due at once. The process that recorded it
    wakes its own worker (wake()), so the follow-up (the delete after a cancellation)
    starts within moments rather than at the next poll. This is only a hint inside one
    process: polling the database stays the mechanism that every process relies on.

Retries
    A failed attempt is retried after a growing delay (BACKOFF_SECONDS), up to
    MAX_ATTEMPTS. A failure that retrying cannot fix (Outcome.permanent) stops at once.
    Then the row is "failed" until the owner retries it by hand
    (POST /bookings/{id}/calendar-sync), which starts the count again.

Refused credentials
    When Google refuses the shared credentials (Outcome.credentials: the refresh token
    expired or was revoked) no call was made and nothing is wrong with the booking. The
    row stays pending, no attempt is counted, and it is tried again after the longest
    delay (credentials_retry_seconds()), so reconnecting the account is all it takes for
    every waiting row to sync. Meanwhile this process's health word is "degraded"
    (monitor.credentials_rejected).

Recovery after a restart
    Nothing to do at startup: pending rows whose time has come, and rows whose lease
    expired, are exactly what the worker looks for. A booking committed just before a
    crash is picked up on the worker's next round.

On the request path
    After a booking is created or cancelled (or retried by hand), the API makes one
    attempt at once and waits up to INLINE_WAIT_SECONDS for it, so the answer usually
    says "synced". If Google is slow the answer says "pending" and the attempt
    finishes in the background, still under its lease.
"""

import asyncio
import contextlib
import logging
import random
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends
from sqlalchemy import func, literal_column, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import get_sessionmaker
from app.google_calendar import CalendarSync, EventDetails, Outcome, Presence, SyncStatus
from app.models import Booking, BookingStatus, CalendarSyncRecord, Room

logger = logging.getLogger("uvicorn.error")

Desired = Literal["present", "absent"]

LEASE_SECONDS = 180
# Delay before attempt n+1 after n failures (the last value repeats). About an hour
# in all before MAX_ATTEMPTS is reached.
BACKOFF_SECONDS: Sequence[int] = (30, 60, 120, 300, 600, 900, 1800)
MAX_ATTEMPTS = 8
# The worker's round: how often it looks for due rows, and how many it takes at once.
POLL_SECONDS = 15
BATCH_SIZE = 10
# How long a request waits for its own attempt before answering "pending".
INLINE_WAIT_SECONDS = 10.0
# F3: after a create whose outcome is unknown, how long a deletion is checked again
# (an event Google commits late would otherwise outlive its cancelled booking). A
# heuristic, not a bound: Google documents no maximum. Set from the
# GOOGLE_CALENDAR_VERIFY_MINUTES setting at start-up (configure()).
VERIFY_FIRST_CHECK_SECONDS = 120
_verify_window_seconds = 15 * 60
# F2: how often each upcoming confirmed booking's event is checked to still exist
# (0: never). Set from GOOGLE_CALENDAR_CHECK_MINUTES at start-up (configure()).
_check_every_seconds = 60 * 60


def configure(*, verify_window_minutes: int, check_every_minutes: int = 60) -> None:
    global _verify_window_seconds, _check_every_seconds
    _verify_window_seconds = verify_window_minutes * 60
    _check_every_seconds = check_every_minutes * 60


def credentials_retry_seconds() -> float:
    """Delay after Google refused the credentials: the longest backoff, jittered alike."""
    return backoff_seconds(len(BACKOFF_SECONDS))


def backoff_seconds(failures: int) -> float:
    """Delay after `failures` failed attempts, with +-10% jitter so processes spread out."""
    base = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS)) - 1]
    return base * random.uniform(0.9, 1.1)


# --- Recording what must happen (inside the caller's transaction) -----------------


async def mark_present(db: AsyncSession, booking_id: uuid.UUID) -> None:
    """A new confirmed booking: its event must exist. Not committed here."""
    await db.execute(insert(CalendarSyncRecord).values(booking_id=booking_id, desired="present"))


async def mark_absent(db: AsyncSession, booking_id: uuid.UUID) -> None:
    """A cancelled booking: its event must go. Not committed here.

    Also for bookings that have no row (made before migration 0009, or while sync
    was off): deleting an event that never existed is harmless.
    """
    await db.execute(_upsert(booking_id, "absent"))


def _upsert(  # noqa: ANN202 (SQLAlchemy statement)
    booking_id: uuid.UUID, desired: Desired, *, new_request: bool = False
):
    """Insert the row, or set desired and start over: pending, attempts 0, due now.

    The revision goes up if desired actually changes, or always for a new_request (a
    manual retry). A lease held by a running attempt is left alone; the revision check
    stops that attempt from recording its result over this fresh start.
    """
    statement = insert(CalendarSyncRecord).values(booking_id=booking_id, desired=desired)
    table = CalendarSyncRecord.__table__
    bump = (
        literal_column("1")
        if new_request
        else literal_column("CASE WHEN calendar_sync.desired = excluded.desired THEN 0 ELSE 1 END")
    )
    return statement.on_conflict_do_update(
        index_elements=[table.c.booking_id],
        set_={
            "desired": statement.excluded.desired,
            "revision": table.c.revision + bump,
            "state": "pending",
            "attempts": 0,
            "next_attempt_at": func.now(),
            "last_error": None,
            "updated_at": func.now(),
        },
    )


async def requeue(db: AsyncSession, booking: Booking) -> None:
    """A manual retry: whatever happened before, try again now. Commits.

    A new revision, so an attempt already running cannot overwrite this fresh start
    with its own result (a failure would otherwise count against the new attempts, or
    mark the row failed again).
    """
    desired: Desired = "present" if booking.status == BookingStatus.CONFIRMED else "absent"
    await db.execute(_upsert(booking.id, desired, new_request=True))
    await db.commit()


# --- Reading ---------------------------------------------------------------------


async def states(db: AsyncSession, booking_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The stored state per booking; bookings without a row are absent from the result."""
    if not booking_ids:
        return {}
    rows = await db.execute(
        select(CalendarSyncRecord.booking_id, CalendarSyncRecord.state).where(
            CalendarSyncRecord.booking_id.in_(booking_ids)
        )
    )
    return {booking_id: state for booking_id, state in rows.all()}


def shown_status(enabled: bool, state: str | None) -> SyncStatus | None:
    """calendar_sync for an API answer. None: nothing is known (no row yet)."""
    if not enabled:
        return "disabled"
    if state in ("synced", "pending", "failed"):
        return state  # type: ignore[return-value]
    return None


# --- Leases --------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    """A lease on one row: who holds it, and what that row asked for when it was taken."""

    booking_id: uuid.UUID
    token: uuid.UUID
    desired: Desired
    revision: int


# Taking over an expired lease (its process stopped mid-attempt) leaves that attempt's
# outcome unknown, so the verification window opens (F3); greatest() ignores NULL.
_TAKEOVER_OPENS_WINDOW = """
           verify_absent_until = CASE
               WHEN lease_expires_at IS NOT NULL AND lease_expires_at <= now()
               THEN greatest(verify_absent_until, now() + make_interval(secs => :window))
               ELSE verify_absent_until END"""

_CLAIM_ONE = text(
    """
    UPDATE calendar_sync
       SET lease_token = :token,
           lease_expires_at = now() + make_interval(secs => :lease),
           updated_at = now(),"""
    + _TAKEOVER_OPENS_WINDOW
    + """
     WHERE booking_id = :booking_id
       AND (lease_expires_at IS NULL OR lease_expires_at <= now())
    RETURNING booking_id, desired, revision
    """
)

# Due work, oldest first. A row with an expired lease is due again whatever its time
# says: its process stopped mid-attempt. A row being verified (F3) is due at its next
# check, whatever its state. SKIP LOCKED: rows another worker is claiming at this very
# moment are left to it, without waiting. All three arms imply the predicate of
# ix_calendar_sync_due (state = 'pending' OR lease_expires_at IS NOT NULL OR
# verify_absent_until IS NOT NULL), so this is an index scan over the working set,
# never a scan of every booking's row; keep it so (tests/test_calendar_sync_migration.py
# checks the plan).
_CLAIM_DUE = text(
    """
    UPDATE calendar_sync AS c
       SET lease_token = :token,
           lease_expires_at = now() + make_interval(secs => :lease),
           updated_at = now(),"""
    + _TAKEOVER_OPENS_WINDOW  # unqualified: the subquery below exposes only booking_id
    + """
      FROM (
            SELECT booking_id
              FROM calendar_sync
             WHERE (state = 'pending' AND next_attempt_at <= now()
                    AND (lease_expires_at IS NULL OR lease_expires_at <= now()))
                OR (lease_expires_at IS NOT NULL AND lease_expires_at <= now())
                OR (verify_absent_until IS NOT NULL AND next_attempt_at <= now()
                    AND lease_expires_at IS NULL)
             ORDER BY next_attempt_at
             LIMIT :limit
               FOR UPDATE SKIP LOCKED
           ) AS due
     WHERE c.booking_id = due.booking_id
    RETURNING c.booking_id, c.desired, c.revision
    """
)


async def claim_one(
    sessions: async_sessionmaker[AsyncSession], booking_id: uuid.UUID
) -> Claim | None:
    """Take the lease on one booking's row, or None if someone else holds it (or no row)."""
    token = uuid.uuid4()
    async with sessions() as db, db.begin():
        row = (
            await db.execute(
                _CLAIM_ONE,
                {
                    "token": token,
                    "lease": LEASE_SECONDS,
                    "booking_id": booking_id,
                    "window": _verify_window_seconds,
                },
            )
        ).first()
    return None if row is None else Claim(row.booking_id, token, row.desired, row.revision)


async def claim_due(sessions: async_sessionmaker[AsyncSession], limit: int) -> list[Claim]:
    """Take the leases on up to `limit` due rows. One token for the batch is enough:
    each row's lease is still checked per row when its outcome is written."""
    token = uuid.uuid4()
    async with sessions() as db, db.begin():
        rows = (
            await db.execute(
                _CLAIM_DUE,
                {
                    "token": token,
                    "lease": LEASE_SECONDS,
                    "limit": limit,
                    "window": _verify_window_seconds,
                },
            )
        ).all()
    return [Claim(row.booking_id, token, row.desired, row.revision) for row in rows]


# --- One attempt -------------------------------------------------------------------


async def _details(db: AsyncSession, booking_id: uuid.UUID) -> EventDetails | None:
    row = (
        await db.execute(
            select(Booking.id, Booking.title, Booking.start_at, Booking.end_at, Room.name)
            .join(Room, Room.id == Booking.room_id)
            .where(Booking.id == booking_id)
        )
    ).first()
    if row is None:
        return None
    return EventDetails(
        booking_id=row.id,
        title=row.title,
        start_at=row.start_at,
        end_at=row.end_at,
        room_name=row.name,
    )


async def attempt(
    sessions: async_sessionmaker[AsyncSession], calendar: CalendarSync, claim: Claim
) -> SyncStatus:
    """Call Google once for a claimed row, then record the outcome. Never raises."""
    try:
        if claim.desired == "present":
            async with sessions() as db:
                details = await _details(db, claim.booking_id)
            if details is None:  # cannot happen while the foreign key RESTRICTs
                outcome = Outcome(ok=False, permanent=True, reason="booking not found")
            else:
                outcome = await calendar.ensure_event(details)
        else:
            outcome = await calendar.remove_event(claim.booking_id)
    except Exception as error:  # a bug must not leave the lease to time out silently
        logger.warning(
            "Google Calendar sync stopped for booking %s: %s",
            claim.booking_id,
            type(error).__name__,
        )
        outcome = Outcome(ok=False, reason=type(error).__name__)
    return await record(sessions, claim, outcome)


async def record(
    sessions: async_sessionmaker[AsyncSession], claim: Claim, outcome: Outcome
) -> SyncStatus:
    """Write an attempt's outcome, only while still holding the lease. Returns the state.

    - Lease lost (taken over after expiring): nothing is written; "pending".
    - A newer revision (desired changed, or a manual retry, meanwhile): the result is
      for the old request, so the row stays pending and is due at once, and this
      process's worker is woken for it once that is committed.
    - Success: synced. Failure: pending with backoff, or failed when retrying cannot
      help or the attempts are used up.
    - Refused credentials: pending (or still synced, for a check), no attempt counted,
      due again after the longest backoff.
    """
    # What Google said about the credentials is true whoever holds the lease now, so it
    # is noted before anything is written. Only a success withdraws it: an ordinary
    # failure, or a round with nothing to do, says nothing about them either way.
    if outcome.credentials:
        monitor.credentials_rejected = True
    elif outcome.ok:
        monitor.credentials_rejected = False
    state, superseded = await _record(sessions, claim, outcome)
    if superseded:
        wake()  # after the commit: the lease is released, so the worker can claim it
    if state == "synced":
        monitor.last_success_at = time.monotonic()
    return state


async def _record(
    sessions: async_sessionmaker[AsyncSession], claim: Claim, outcome: Outcome
) -> tuple[SyncStatus, bool]:
    """record(), returning also whether the attempt was superseded by a newer revision."""
    async with sessions() as db, db.begin():
        row = await db.scalar(
            select(CalendarSyncRecord)
            .where(
                CalendarSyncRecord.booking_id == claim.booking_id,
                CalendarSyncRecord.lease_token == claim.token,
            )
            .with_for_update()
        )
        if row is None:
            return "pending", False
        # A synced row is only ever claimed for a verification check (F3).
        verifying = row.state == "synced"
        row.lease_token = None
        row.lease_expires_at = None
        now = await db.scalar(select(func.now()))
        row.last_attempt_at = now
        if outcome.unknown and claim.desired == "present":
            # Before the revision check: a create cut short by a cancellation is exactly
            # the one whose event may still appear (F3).
            _open_window(row, now)
        if row.revision != claim.revision:
            row.state = "pending"
            row.next_attempt_at = now
            return "pending", True
        if outcome.ok:
            row.state = "synced"
            row.attempts = 0
            row.last_error = None
            _next_check(row, now, verifying=verifying)
            return "synced", False
        if outcome.credentials:
            # The shared credentials were refused, not this booking's request: it keeps
            # its attempts and its state, and waits the longest delay like the rest.
            row.last_error = (outcome.reason or "unknown")[:300]
            row.next_attempt_at = now + timedelta(seconds=credentials_retry_seconds())
            if verifying:
                return "synced", False
            row.state = "pending"
            return "pending", False
        row.attempts += 1
        row.last_error = (outcome.reason or "unknown")[:300]
        if verifying:
            # The deletion stands (the booking shows synced); only the check is retried.
            if row.attempts >= MAX_ATTEMPTS:
                row.verify_absent_until = None
                logger.warning(
                    "Google Calendar sync stopped checking booking %s for a late event: %s",
                    claim.booking_id,
                    row.last_error,
                )
                return "synced", False
            row.next_attempt_at = now + timedelta(seconds=backoff_seconds(row.attempts))
            return "synced", False
        if outcome.permanent or row.attempts >= MAX_ATTEMPTS:
            row.state = "failed"
            logger.warning(
                "Google Calendar sync gave up on booking %s after %d attempt(s): %s",
                claim.booking_id,
                row.attempts,
                row.last_error,
            )
            return "failed", False
        row.state = "pending"
        row.next_attempt_at = await db.scalar(
            text("SELECT now() + make_interval(secs => :s)"), {"s": backoff_seconds(row.attempts)}
        )
        return "pending", False


def _open_window(row: CalendarSyncRecord, now: datetime) -> None:
    """Check deletions until now + the window (F3); an open window is never shortened."""
    window_end = now + timedelta(seconds=_verify_window_seconds)
    if row.verify_absent_until is None or row.verify_absent_until < window_end:
        row.verify_absent_until = window_end


def _next_check(row: CalendarSyncRecord, now: datetime, *, verifying: bool) -> None:
    """After a success: when to look again for a late event (F3), if at all.

    A live event is known (desired present), or the window has ended: no more checks.
    Otherwise two checks: about VERIFY_FIRST_CHECK_SECONDS after the deletion, and at
    the end of the window. Each check is the deletion again: DELETE removes an event
    that appeared late, and answers 404 or 410 when there is none.
    """
    until = row.verify_absent_until
    if until is None:
        return
    if row.desired == "present" or until <= now:
        row.verify_absent_until = None
        return
    first = now + timedelta(seconds=VERIFY_FIRST_CHECK_SECONDS)
    row.next_attempt_at = until if verifying else min(first, until)


# --- On the request path -------------------------------------------------------

# Attempts still running after their request answered "pending". Kept referenced so
# they are not garbage-collected; awaited by drain() at shutdown (and in tests).
_inline: set[asyncio.Task[SyncStatus]] = set()


async def sync_now(
    sessions: async_sessionmaker[AsyncSession], calendar: CalendarSync, booking_id: uuid.UUID
) -> SyncStatus:
    """One attempt for this booking now, waiting up to INLINE_WAIT_SECONDS.

    "pending" if another process holds the lease (it is already on it) or if the
    attempt takes longer; it then completes in the background.
    """
    claim = await claim_one(sessions, booking_id)
    if claim is None:
        async with sessions() as db:
            state = (await states(db, [booking_id])).get(booking_id)
        return "pending" if state in (None, "pending") else state  # type: ignore[return-value]
    task = asyncio.create_task(attempt(sessions, calendar, claim))
    _inline.add(task)
    task.add_done_callback(_inline.discard)
    done, _ = await asyncio.wait({task}, timeout=INLINE_WAIT_SECONDS)
    return task.result() if done else "pending"


async def drain() -> None:
    """Wait for attempts that outlived their requests."""
    while _inline:
        await asyncio.gather(*list(_inline), return_exceptions=True)


# --- The background worker ------------------------------------------------------


async def run_once(
    sessions: async_sessionmaker[AsyncSession],
    calendar: CalendarSync,
    limit: int = BATCH_SIZE,
) -> int:
    """One round: claim due rows and attempt each. Returns how many were attempted."""
    claims = await claim_due(sessions, limit)
    if claims:
        await asyncio.gather(*(attempt(sessions, calendar, claim) for claim in claims))
    return len(claims)


# The wake-up events of the workers running in this process (normally one).
_wakers: set[asyncio.Event] = set()


def wake() -> None:
    """Start this process's next worker round now instead of at its next poll.

    Only a hint, and only within this process: with no worker here (sync off, or in a
    test) it does nothing, and the row is still found by polling the database.
    """
    for event in _wakers:
        event.set()


async def worker(sessions: async_sessionmaker[AsyncSession], calendar: CalendarSync) -> None:
    """Runs until cancelled (API shutdown). Every API process runs one; leases keep
    them from ever working on the same row at once. Between rounds it waits for the
    poll interval or a wake(), whichever comes first."""
    logger.info("Google Calendar sync worker started")
    woken = asyncio.Event()
    _wakers.add(woken)
    monitor.running = True
    try:
        while True:
            woken.clear()  # a wake() during this round brings the next one forward
            monitor.heartbeat_at = time.monotonic()
            try:
                done = await run_once(sessions, calendar)
                monitor.last_round_failed = False
            except Exception as error:  # the database may be briefly unreachable
                logger.warning("Google Calendar sync worker round failed: %s", type(error).__name__)
                monitor.last_round_failed = True
                done = 0
            monitor.heartbeat_at = time.monotonic()
            # Between rounds, never during one: no lock is held, no attempt is waiting.
            await check_present(sessions, calendar)
            await measure(sessions)
            report()
            # A full batch suggests more is due: go again at once.
            if done < BATCH_SIZE:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(woken.wait(), POLL_SECONDS * random.uniform(0.8, 1.2))
    finally:
        _wakers.discard(woken)
        monitor.running = False


# --- Presence checks: events deleted by hand (F2) -----------------------------------
#
# A synced event can be deleted by someone in Google Calendar; nothing tells the app.
# So the worker looks, between its rounds and at most once a CHECK_ROUND_SECONDS, at a
# few upcoming confirmed bookings whose event was last confirmed longest ago (at most
# once per _check_every_seconds each). A check holds the row's lease like any attempt,
# and its finding is written only while the lease is held and the revision unchanged:
# a cancellation or manual retry meanwhile wins, and is then handled as usual.
#
# A deleted event makes the row pending again; the normal create then restores it
# under the same id (GOOGLE_CALENDAR_RESTORE_DELETED) or marks the booking failed, so
# an admin sees it. No new event id is ever made, so a check cannot cause a duplicate.

CHECK_ROUND_SECONDS = 60
CHECK_BATCH = 5
_last_check_round: float | None = None

_CLAIM_CHECKS = text(
    """
    UPDATE calendar_sync AS c
       SET lease_token = :token,
           lease_expires_at = now() + make_interval(secs => :lease),
           updated_at = now()
      FROM (
            SELECT s.booking_id
              FROM calendar_sync AS s
              JOIN bookings AS b ON b.id = s.booking_id
             WHERE s.state = 'synced' AND s.desired = 'present'
               AND s.lease_token IS NULL AND s.verify_absent_until IS NULL
               AND b.status = 'confirmed' AND b.end_at > now()
               AND (s.last_attempt_at IS NULL
                    OR s.last_attempt_at <= now() - make_interval(secs => :every))
             ORDER BY s.last_attempt_at NULLS FIRST, s.booking_id
             LIMIT :limit
               FOR UPDATE OF s SKIP LOCKED
           ) AS due
     WHERE c.booking_id = due.booking_id
    RETURNING c.booking_id, c.desired, c.revision
    """
)


async def claim_checks(sessions: async_sessionmaker[AsyncSession], limit: int) -> list[Claim]:
    """Take the leases on up to `limit` synced events due for a presence check."""
    token = uuid.uuid4()
    async with sessions() as db, db.begin():
        rows = (
            await db.execute(
                _CLAIM_CHECKS,
                {
                    "token": token,
                    "lease": LEASE_SECONDS,
                    "limit": limit,
                    "every": _check_every_seconds,
                },
            )
        ).all()
    return [Claim(row.booking_id, token, row.desired, row.revision) for row in rows]


async def record_check(
    sessions: async_sessionmaker[AsyncSession], claim: Claim, presence: Presence | None
) -> SyncStatus:
    """Write what a presence check found, only while holding the lease. Returns the state."""
    woken = False
    async with sessions() as db, db.begin():
        row = await db.scalar(
            select(CalendarSyncRecord)
            .where(
                CalendarSyncRecord.booking_id == claim.booking_id,
                CalendarSyncRecord.lease_token == claim.token,
            )
            .with_for_update()
        )
        if row is None:  # the lease expired and was taken over: theirs to report
            return "pending"
        row.lease_token = None
        row.lease_expires_at = None
        now = await db.scalar(select(func.now()))
        if row.revision != claim.revision or row.state != "synced":
            # A cancellation or manual retry arrived during the check: it is pending
            # already, and is handled as usual (it no longer asks for this event).
            row.next_attempt_at = now
            woken = True
            state: SyncStatus = row.state  # type: ignore[assignment]
        else:
            # Also when the check could not tell: the next one comes a full interval
            # later, so an unreachable Google is not asked again every round.
            row.last_attempt_at = now
            state = "synced"
            if presence == "deleted":
                row.state = state = "pending"
                row.attempts = 0
                row.next_attempt_at = now
                row.last_error = "event deleted in Google Calendar"
                woken = True
                logger.warning(
                    "Google Calendar event of booking %s was deleted in Google", claim.booking_id
                )
            elif presence == "foreign":
                row.state = state = "failed"
                row.last_error = "the event id is taken by an event that is not this booking's"
                logger.warning(
                    "Google Calendar event id of booking %s holds another event", claim.booking_id
                )
    if woken:
        wake()  # after the commit, so the worker can claim the row at once
    return state


async def check_present(
    sessions: async_sessionmaker[AsyncSession],
    calendar: CalendarSync,
    *,
    force: bool = False,
) -> int:
    """One round of presence checks, if one is due. Returns how many were checked.

    Never raises: a failure here must not stop the worker's own rounds.
    """
    global _last_check_round
    now = time.monotonic()
    if _check_every_seconds <= 0:
        return 0
    if not force and _last_check_round is not None:
        if now - _last_check_round < CHECK_ROUND_SECONDS:
            return 0
    _last_check_round = now
    try:
        claims = await claim_checks(sessions, CHECK_BATCH)

        async def one(claim: Claim) -> None:
            try:
                presence = await calendar.check_event(claim.booking_id)
            except Exception as error:  # a bug must not leave the lease to time out
                logger.warning(
                    "Google Calendar check stopped for booking %s: %s",
                    claim.booking_id,
                    type(error).__name__,
                )
                presence = None
            await record_check(sessions, claim, presence)

        await asyncio.gather(*(one(claim) for claim in claims))
    except Exception as error:  # the database may be briefly unreachable
        logger.warning("Google Calendar presence checks failed: %s", type(error).__name__)
        return 0
    return len(claims)


# --- Monitoring ----------------------------------------------------------------------
#
# Kept in this process only, by the worker; nothing here is read on the request path
# except the cached values. The public health check gets one coarse word from status();
# operators get counts in the log line and from scripts/calendar_sync_status.py. No
# booking ids, titles, names, errors or tokens in any of them.

# The backlog is counted at most this often, by the worker between its rounds (it is
# polling the database anyway, so this never keeps a sleeping database awake).
MEASURE_SECONDS = 60
# How often the counts go to the log.
REPORT_SECONDS = 300
# A worker that has neither started nor finished a round for this long is stuck. Above
# the longest round Google's timeouts allow, below the lease (LEASE_SECONDS).
HEARTBEAT_STALE_SECONDS = 120
# Work due this long ago and still not done means the worker is not keeping up.
OLDEST_DUE_LIMIT_SECONDS = 15 * 60

# failed: only for bookings that have not ended. A failure is something to act on while
# its booking is still to come or under way; once the booking has ended there is nothing
# left to put right, and counting it for ever would keep the health check "degraded" so
# that it could never show a new failure. Every sync row has its booking (booking_id is the
# primary key and a RESTRICT foreign key), so the join drops nothing, and pending is
# counted as before.
_BACKLOG = text(
    """
    SELECT count(*) FILTER (WHERE c.state = 'pending') AS pending,
           count(*) FILTER (WHERE c.state = 'failed' AND b.end_at > now()) AS failed,
           coalesce(extract(epoch FROM now() - min(c.next_attempt_at)
               FILTER (WHERE c.state = 'pending' AND c.next_attempt_at <= now())), 0) AS oldest_due
      FROM calendar_sync AS c
      JOIN bookings AS b ON b.id = c.booking_id
    """
)


@dataclass
class Backlog:
    pending: int
    failed: int  # failed for good, for bookings that have not ended
    oldest_due_seconds: float  # how long the oldest due, unfinished work has waited


@dataclass
class Monitor:
    running: bool = False
    heartbeat_at: float | None = None  # time.monotonic() of the last round start or end
    last_round_failed: bool = False
    last_success_at: float | None = None  # this process's last synced outcome
    # Google refused the credentials at this process's last attempt that could tell
    # (record()). Cleared only by a later success. Read and written on the event loop.
    credentials_rejected: bool = False
    backlog: Backlog | None = None
    measured_at: float | None = None
    measure_failed: bool = False
    reported_at: float | None = None


monitor = Monitor()


async def measure(sessions: async_sessionmaker[AsyncSession], *, force: bool = False) -> None:
    """Count the backlog, at most every MEASURE_SECONDS. One short read; never raises."""
    now = time.monotonic()
    if (
        not force
        and monitor.measured_at is not None
        and now - monitor.measured_at < MEASURE_SECONDS
    ):
        return
    monitor.measured_at = now
    try:
        async with sessions() as db:
            row = (await db.execute(_BACKLOG)).one()
        monitor.backlog = Backlog(int(row.pending), int(row.failed), float(row.oldest_due))
        monitor.measure_failed = False
    except Exception as error:
        logger.warning("Google Calendar sync backlog count failed: %s", type(error).__name__)
        monitor.measure_failed = True


def _age(since: float | None, now: float) -> str:
    return "never" if since is None else f"{int(now - since)}s"


def report(*, force: bool = False) -> None:
    """The operator's line, at most every REPORT_SECONDS. Counts only."""
    now = time.monotonic()
    if not force and monitor.reported_at is not None and now - monitor.reported_at < REPORT_SECONDS:
        return
    monitor.reported_at = now
    backlog = monitor.backlog
    counts = (
        f"pending={backlog.pending} failed={backlog.failed}"
        f" oldest_due={int(backlog.oldest_due_seconds)}s"
        if backlog
        else "backlog=unknown"
    )
    logger.info(
        "Google Calendar sync: %s %s last_success=%s",
        status(True),
        counts,
        _age(monitor.last_success_at, now),
    )


def status(enabled: bool) -> Literal["off", "ok", "degraded"]:
    """One coarse word for the public health check: off, ok or degraded.

    degraded: the worker is not running or has stalled, its last round or count failed,
    Google refused the credentials and no sync has succeeded since, the sync of a
    booking that has not ended has failed for good, or due work has waited over
    OLDEST_DUE_LIMIT_SECONDS.

    credentials_rejected is this process's own observation. After a restart it is
    unknown again until the next attempt, which for rows already waiting can be up to
    credentials_retry_seconds() away; and a success proves only that Google accepted a
    token, which a still-cached access token can do for a while after the refresh
    token was revoked.
    """
    if not enabled:
        return "off"
    now = time.monotonic()
    backlog = monitor.backlog
    healthy = (
        monitor.running
        and monitor.heartbeat_at is not None
        and now - monitor.heartbeat_at <= HEARTBEAT_STALE_SECONDS
        and not monitor.last_round_failed
        and not monitor.measure_failed
        and not monitor.credentials_rejected
        and (
            backlog is None  # not counted yet (the first minute)
            or (backlog.failed == 0 and backlog.oldest_due_seconds <= OLDEST_DUE_LIMIT_SECONDS)
        )
    )
    return "ok" if healthy else "degraded"


# --- FastAPI dependency -----------------------------------------------------------


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Sessions for work that outlives one request's session (tests override this)."""
    return get_sessionmaker()


SessionFactory = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]
