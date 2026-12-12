"""Database-level guarantees for bookings.

These tests write to the table directly, without the API or the service, to
prove that PostgreSQL itself refuses bad data.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Booking
from tests.conftest import EmployeeFactory, at

OVERLAP_CONSTRAINT = "ex_bookings_room_no_overlap"  # room-scoped since 0008


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> uuid.UUID:
    """An employee's id. A plain value, so it stays usable after a failed commit."""
    return (await make_employee()).id


def booking(employee: uuid.UUID, start: datetime, end: datetime, **fields: object) -> Booking:
    return Booking(
        employee_id=employee, title="Direct insert", start_at=start, end_at=end, **fields
    )


async def insert(db: AsyncSession, row: Booking) -> None:
    db.add(row)
    await db.commit()


async def insert_fails(db: AsyncSession, row: Booking, constraint: str) -> None:
    db.add(row)
    with pytest.raises(IntegrityError) as raised:
        await db.commit()
    await db.rollback()
    assert constraint in str(raised.value)


async def test_overlap_constraint_exists_as_a_partial_gist_exclusion(db: AsyncSession) -> None:
    definition = await db.scalar(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
        {"name": OVERLAP_CONSTRAINT},
    )

    assert definition.startswith("EXCLUDE USING gist (room_id WITH =, ")
    assert "tstzrange(start_at, end_at, '[)'" in definition
    assert "WITH &&" in definition
    assert "WHERE ((status = 'confirmed'" in definition


@pytest.mark.parametrize(
    ("start_hour", "end_hour"),
    [(10, 12), (11, 13), (9, 11), (10, 11), (9, 13)],
)
async def test_database_rejects_overlapping_confirmed_bookings(
    db: AsyncSession, layla: uuid.UUID, start_hour: int, end_hour: int
) -> None:
    await insert(db, booking(layla, at(10), at(12)))

    await insert_fails(db, booking(layla, at(start_hour), at(end_hour)), OVERLAP_CONSTRAINT)


async def test_database_accepts_adjacent_bookings(db: AsyncSession, layla: uuid.UUID) -> None:
    await insert(db, booking(layla, at(10), at(11)))
    await insert(db, booking(layla, at(11), at(12)))  # starts exactly when the first ends
    await insert(db, booking(layla, at(9), at(10)))  # ends exactly when the first starts

    assert await db.scalar(select(func.count()).select_from(Booking)) == 3


async def test_cancelled_bookings_do_not_block_the_slot(db: AsyncSession, layla: uuid.UUID) -> None:
    await insert(db, booking(layla, at(10), at(12), status="cancelled"))
    await insert(db, booking(layla, at(10), at(12), status="cancelled"))

    await insert(db, booking(layla, at(10), at(12)))  # confirmed, over two cancelled ones

    assert await db.scalar(select(func.count()).select_from(Booking)) == 3


async def test_cancelling_frees_the_slot_and_reconfirming_is_blocked(
    db: AsyncSession, layla: uuid.UUID
) -> None:
    first = booking(layla, at(10), at(12))
    await insert(db, first)
    first.status = "cancelled"
    await db.commit()
    await insert(db, booking(layla, at(10), at(12)))

    first.status = "confirmed"  # would overlap the replacement
    with pytest.raises(IntegrityError) as raised:
        await db.commit()

    assert OVERLAP_CONSTRAINT in str(raised.value)


async def test_moving_a_booking_onto_another_is_blocked(db: AsyncSession, layla: uuid.UUID) -> None:
    await insert(db, booking(layla, at(10), at(11)))
    second = booking(layla, at(11), at(12))
    await insert(db, second)

    second.start_at = at(10, 30)
    with pytest.raises(IntegrityError):
        await db.commit()


async def test_database_rejects_end_before_or_equal_to_start(
    db: AsyncSession, layla: uuid.UUID
) -> None:
    await insert_fails(db, booking(layla, at(11), at(10)), "ck_bookings_end_after_start")
    await insert_fails(db, booking(layla, at(10), at(10)), "ck_bookings_end_after_start")


async def test_database_rejects_unknown_status(db: AsyncSession, layla: uuid.UUID) -> None:
    await insert_fails(
        db, booking(layla, at(10), at(11), status="tentative"), "ck_bookings_status_valid"
    )


async def test_database_rejects_blank_title(db: AsyncSession, layla: uuid.UUID) -> None:
    row = booking(layla, at(10), at(11))
    row.title = "   "

    await insert_fails(db, row, "ck_bookings_title_not_blank")


async def test_database_requires_an_existing_employee(db: AsyncSession, layla: uuid.UUID) -> None:
    row = booking(layla, at(10), at(11))
    row.employee_id = uuid.uuid4()

    await insert_fails(db, row, "fk_bookings_employee_id_employees")


async def test_employee_with_bookings_cannot_be_deleted(db: AsyncSession, layla: uuid.UUID) -> None:
    await insert(db, booking(layla, at(10), at(11)))

    with pytest.raises(IntegrityError):
        await db.execute(text("DELETE FROM employees WHERE id = :id"), {"id": layla})


async def test_defaults_and_utc_storage(db: AsyncSession, layla: uuid.UUID) -> None:
    await db.execute(
        text(
            "INSERT INTO bookings (employee_id, title, start_at, end_at) "
            "VALUES (:employee, 'Raw', :start, :end)"
        ),
        {"employee": layla, "start": at(10), "end": at(11)},
    )
    row = (await db.execute(text("SELECT * FROM bookings"))).mappings().one()

    assert row["id"] is not None
    assert row["status"] == "confirmed"
    assert row["description"] is None
    assert row["created_at"] == row["updated_at"]
    assert row["start_at"] == at(10)
    assert row["start_at"].astimezone(UTC).hour == 7  # 10:00 Kuwait is 07:00 UTC


async def test_simultaneous_direct_inserts_leave_exactly_one_booking(
    engine: AsyncEngine, db: AsyncSession, layla: uuid.UUID
) -> None:
    """Ten separate connections insert the same slot at once, with no application logic."""
    start, end = at(10), at(11)
    go = asyncio.Event()

    async def attempt() -> bool:
        async with AsyncSession(engine) as session:
            session.add(booking(layla, start, end))
            await go.wait()
            try:
                await session.commit()
            except DBAPIError:  # exclusion violation, or a deadlock PostgreSQL resolved
                return False
            return True

    tasks = [asyncio.create_task(attempt()) for _ in range(10)]
    await asyncio.sleep(0.05)
    go.set()
    outcomes = await asyncio.gather(*tasks)

    assert sum(outcomes) == 1
    assert await db.scalar(select(func.count()).select_from(Booking)) == 1


async def test_simultaneous_overlapping_inserts_never_overlap(
    engine: AsyncEngine, db: AsyncSession, layla: uuid.UUID
) -> None:
    offsets = [0, 30, 60, 90, 15, 45, 75, 0, 30, 60]  # minutes; each booking lasts an hour

    async def attempt(offset: int) -> None:
        start = at(10) + timedelta(minutes=offset)
        async with AsyncSession(engine) as session:
            session.add(booking(layla, start, start + timedelta(hours=1)))
            try:
                await session.commit()
            except DBAPIError:
                pass

    await asyncio.gather(*(attempt(offset) for offset in offsets))

    stored = list(await db.scalars(select(Booking).order_by(Booking.start_at)))
    assert len(stored) >= 1
    for earlier, later in zip(stored, stored[1:], strict=False):
        assert earlier.end_at <= later.start_at
