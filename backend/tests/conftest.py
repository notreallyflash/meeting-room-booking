"""Shared test fixtures.

Tests never touch the development database: every database test uses
TEST_DATABASE_URL, and is skipped with a clear message if that is not set.

Tests also do not depend on the values in the developer's .env file: the app
runs with the fixed settings from make_settings() unless a test changes them
through the use_settings fixture.
"""

import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.auth.passwords import hash_password
from app.config import Settings, get_settings
from app.db import get_session
from app.main import app
from app.models import Booking, Employee
from tests.db_safety import UnsafeTestDatabase, check_test_database_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
# pytest's exit code for a usage error: the whole run stops, nothing else runs.
EXIT_UNSAFE = pytest.ExitCode.USAGE_ERROR

# Fake credentials used only inside the test database.
TEST_PASSWORD = "correct-horse-battery-staple"
# A fresh random throttle key for each test run (never a fixed value).
TEST_THROTTLE_SECRET = secrets.token_urlsafe(48)

KUWAIT = ZoneInfo("Asia/Kuwait")

EmployeeFactory = Callable[..., Awaitable[Employee]]
BookingFactory = Callable[..., Awaitable[Booking]]
ClientFactory = Callable[..., Awaitable[AsyncClient]]
SettingsSetter = Callable[..., Settings]


# --- Settings -------------------------------------------------------------------


def make_settings(**overrides: object) -> Settings:
    """Fixed settings for tests: 30-minute slots, Kuwait time, no optional rules."""
    values: dict[str, object] = {
        "database_url": "postgresql+asyncpg://unused:unused@127.0.0.1:1/unused",
        "room_name": "Test Room",
        "office_timezone": "Asia/Kuwait",
        "slot_minutes": 30,
        "session_hours": 12,
        "session_cookie_secure": True,
        "office_open": None,
        "office_close": None,
        "working_days": None,
        "max_booking_minutes": None,
        "max_advance_days": None,
        "login_throttle_hash_secret": TEST_THROTTLE_SECRET,
    }
    return Settings(_env_file=None, **{**values, **overrides})


@pytest.fixture(autouse=True)
def use_settings() -> Iterator[SettingsSetter]:
    """Runs the app with make_settings(); call it in a test to change rules."""

    def apply(**overrides: object) -> Settings:
        settings = make_settings(**overrides)
        app.dependency_overrides[get_settings] = lambda: settings
        return settings

    apply()
    yield apply
    app.dependency_overrides.pop(get_settings, None)


# --- Time helpers ---------------------------------------------------------------


def base_day() -> date:
    """A day safely in the future, in Kuwait time."""
    return datetime.now(KUWAIT).date() + timedelta(days=7)


def at(hour: int, minute: int = 0, *, day: int = 0) -> datetime:
    """Kuwait wall-clock time on base_day() plus `day` days."""
    return datetime.combine(base_day() + timedelta(days=day), time(hour, minute), tzinfo=KUWAIT)


def iso(value: datetime) -> str:
    return value.isoformat()


# --- Database -------------------------------------------------------------------


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """The test database URL, checked before anything connects to it.

    Every fixture that touches the database (migrations, the engine and its TRUNCATE
    cleanup) depends on this one, so an unsafe URL stops the run before any of them.
    """
    settings = get_settings()
    url = settings.test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    try:
        check_test_database_url(url, settings.database_url)
    except UnsafeTestDatabase as error:
        pytest.exit(f"Refusing to run the database tests: {error}", returncode=EXIT_UNSAFE)
    return url


@pytest.fixture(scope="session")
def alembic_config(test_database_url: str) -> Config:
    config = Config(BACKEND_DIR / "alembic.ini")
    config.attributes["database_url"] = test_database_url
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture(scope="session")
def migrated_database(alembic_config: Config) -> None:
    """Bring the test database schema up to date once per test run."""
    command.upgrade(alembic_config, "head")


@pytest.fixture
async def engine(test_database_url: str, migrated_database: None) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(test_database_url, pool_size=20)
    yield engine
    async with engine.begin() as connection:  # leave no rows behind for the next test
        await connection.execute(text("TRUNCATE employees, login_throttles CASCADE"))
    await engine.dispose()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session


# --- HTTP clients ---------------------------------------------------------------


@pytest.fixture
async def make_client(engine: AsyncEngine) -> AsyncIterator[ClientFactory]:
    """Creates HTTP clients wired to the app, with the database pointed at the test DB.

    Each client keeps its own cookies, like a separate browser, and uses https
    so that Secure cookies are sent back. Pass an employee's email to get a
    client that is already logged in as them.
    """

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    clients: list[AsyncClient] = []

    async def make(logged_in_as: str | None = None) -> AsyncClient:
        http = AsyncClient(transport=ASGITransport(app=app), base_url="https://test")
        clients.append(http)
        if logged_in_as:
            response = await http.post(
                "/api/v1/auth/login", json={"email": logged_in_as, "password": TEST_PASSWORD}
            )
            assert response.status_code == 200, response.text
        return http

    yield make
    for http in clients:
        await http.aclose()
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture
async def client(make_client: ClientFactory) -> AsyncClient:
    """A client that is not logged in."""
    return await make_client()


# --- Data factories -------------------------------------------------------------


@pytest.fixture
def make_employee(db: AsyncSession) -> EmployeeFactory:
    async def make(
        email: str = "layla@example.com",
        full_name: str = "Layla Test",
        password: str | None = TEST_PASSWORD,
        is_active: bool = True,
    ) -> Employee:
        employee = Employee(
            email=email,
            full_name=full_name,
            password_hash=hash_password(password) if password else None,
            is_active=is_active,
        )
        db.add(employee)
        await db.commit()
        return employee

    return make


@pytest.fixture
def make_booking(db: AsyncSession) -> BookingFactory:
    """Inserts a booking directly, bypassing API rules (for example, one in the past)."""

    async def make(
        employee: Employee,
        start_at: datetime,
        end_at: datetime,
        title: str = "Existing meeting",
        status: str = "confirmed",
        description: str | None = None,
    ) -> Booking:
        booking = Booking(
            employee_id=employee.id,
            title=title,
            description=description,
            start_at=start_at,
            end_at=end_at,
            status=status,
        )
        db.add(booking)
        await db.commit()
        await db.refresh(booking)
        return booking

    return make
