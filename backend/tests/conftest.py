"""Shared test fixtures.

Tests never touch the development database: every database test uses
TEST_DATABASE_URL, and is skipped with a clear message if that is not set.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.auth.passwords import hash_password
from app.config import get_settings
from app.db import get_session
from app.main import app
from app.models import Employee

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Fake credentials used only inside the test database.
TEST_PASSWORD = "correct-horse-battery-staple"

EmployeeFactory = Callable[..., Awaitable[Employee]]


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = get_settings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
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
    engine = create_async_engine(test_database_url)
    yield engine
    async with engine.begin() as connection:  # leave no rows behind for the next test
        await connection.execute(text("TRUNCATE employees CASCADE"))
    await engine.dispose()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
async def client(engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """HTTP client wired to the app, with the database pointed at the test DB.

    It keeps cookies between requests like a browser, and uses https so that
    Secure cookies are sent back.
    """

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://test") as http:
        yield http
    app.dependency_overrides.clear()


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
