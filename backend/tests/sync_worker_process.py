"""A separate OS process running sync worker rounds, for the multi-process test.

Started by tests/test_calendar_sync_state.py, never by the app. Reads the test
database URL from the environment (SYNC_TEST_DATABASE_URL, set by the test from its
checked TEST_DATABASE_URL), waits until a shared start time so every process races
for the same rows, then runs rounds until none are due, recording each booking it
handled in its own output file. Google is a fake: nothing leaves the machine.
"""

import asyncio
import os
import sys
import time
import uuid

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import calendar_sync
from app.google_calendar import EventDetails, Outcome


class SlowFakeCalendar:
    enabled = True

    def __init__(self, output: str) -> None:
        self.output = output

    async def _handle(self, booking_id: uuid.UUID) -> Outcome:
        await asyncio.sleep(0.2)  # long enough for the other processes to race
        with open(self.output, "a", encoding="utf-8") as file:
            file.write(f"{booking_id}\n")
        return Outcome(ok=True)

    async def ensure_event(self, details: EventDetails) -> Outcome:
        return await self._handle(details.booking_id)

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome:
        return await self._handle(booking_id)


async def main(output: str, start_at: float) -> None:
    engine = create_async_engine(os.environ["SYNC_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    calendar = SlowFakeCalendar(output)
    open(output, "w", encoding="utf-8").close()
    await asyncio.sleep(max(0.0, start_at - time.time()))
    while await calendar_sync.run_once(sessions, calendar, limit=2):
        pass
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], float(sys.argv[2])))
