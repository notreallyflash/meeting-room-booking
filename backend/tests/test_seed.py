"""The seed script: repeatable, and careful with the password."""

import io
import logging
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import seed
from app.auth import sessions
from app.auth.passwords import verify_password
from app.models import Employee

SEED_PASSWORD = "seed-test-password-123"
PEOPLE = [("Sara Seed", "Sara.Seed@Example.com")]


@pytest.fixture
def seed_uses_test_database(monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine) -> None:
    monkeypatch.setattr(seed, "get_sessionmaker", lambda: async_sessionmaker(engine))


@pytest.fixture(autouse=True)
def no_password_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(seed.PASSWORD_ENV_VAR, raising=False)


async def count_employees(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Employee))


# --- seed_employees -----------------------------------------------------------


async def test_seed_creates_an_active_employee_with_a_hashed_password(db: AsyncSession) -> None:
    results = await seed.seed_employees(db, PEOPLE, SEED_PASSWORD)

    employee = await db.scalar(select(Employee))
    assert results == [seed.SeedResult("sara.seed@example.com", "created")]
    assert employee.email == "sara.seed@example.com"  # normalised
    assert employee.is_active is True
    assert employee.password_hash.startswith("$argon2id$")
    assert SEED_PASSWORD not in employee.password_hash
    assert verify_password(SEED_PASSWORD, employee.password_hash)


async def test_seed_is_repeatable_and_leaves_existing_employees_alone(db: AsyncSession) -> None:
    await seed.seed_employees(db, PEOPLE, SEED_PASSWORD)
    original_hash = await db.scalar(select(Employee.password_hash))

    results = await seed.seed_employees(db, PEOPLE, "a-different-password-456")

    assert results == [seed.SeedResult("sara.seed@example.com", "already exists, unchanged")]
    assert await count_employees(db) == 1
    assert await db.scalar(select(Employee.password_hash)) == original_hash


async def test_seed_resets_a_password_only_when_asked(db: AsyncSession) -> None:
    await seed.seed_employees(db, PEOPLE, SEED_PASSWORD)

    results = await seed.seed_employees(db, PEOPLE, "a-different-password-456", reset_password=True)

    stored = await db.scalar(select(Employee.password_hash))
    assert results[0].outcome == "password reset"
    assert verify_password("a-different-password-456", stored)
    assert not verify_password(SEED_PASSWORD, stored)


async def sign_in(db: AsyncSession, employee: Employee) -> str:
    token = await sessions.create_session(db, employee, timedelta(hours=1))
    await db.commit()
    return token


async def test_password_reset_signs_the_employee_out_everywhere(db: AsyncSession) -> None:
    await seed.seed_employees(db, PEOPLE + [("Other Person", "other@example.com")], SEED_PASSWORD)
    sara = await db.scalar(select(Employee).where(Employee.email == "sara.seed@example.com"))
    other = await db.scalar(select(Employee).where(Employee.email == "other@example.com"))
    laptop, phone = await sign_in(db, sara), await sign_in(db, sara)
    other_token = await sign_in(db, other)

    await seed.seed_employees(db, PEOPLE, "a-different-password-456", reset_password=True)

    assert await sessions.get_session_employee(db, laptop) is None
    assert await sessions.get_session_employee(db, phone) is None
    assert (await sessions.get_session_employee(db, other_token)).id == other.id  # untouched


async def test_seeding_without_reset_keeps_existing_sessions(db: AsyncSession) -> None:
    await seed.seed_employees(db, PEOPLE, SEED_PASSWORD)
    sara = await db.scalar(select(Employee))
    token = await sign_in(db, sara)

    await seed.seed_employees(db, PEOPLE, "a-different-password-456")  # no --reset-password

    assert (await sessions.get_session_employee(db, token)).id == sara.id


async def test_seed_refuses_a_short_password(db: AsyncSession) -> None:
    with pytest.raises(seed.SeedError):
        await seed.seed_employees(db, PEOPLE, "short")

    assert await count_employees(db) == 0


# --- Password input -----------------------------------------------------------


def test_password_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(seed.PASSWORD_ENV_VAR, SEED_PASSWORD)

    assert seed.resolve_password() == SEED_PASSWORD


def test_password_is_prompted_without_echo_when_not_in_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts = []

    def fake_getpass(prompt: str) -> str:
        prompts.append(prompt)
        return SEED_PASSWORD

    monkeypatch.setattr(seed.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(seed.getpass, "getpass", fake_getpass)

    assert seed.resolve_password() == SEED_PASSWORD
    assert len(prompts) == 2  # asked twice to catch typing mistakes


def test_mismatched_prompt_entries_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([SEED_PASSWORD, SEED_PASSWORD + "typo"])
    monkeypatch.setattr(seed.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(seed.getpass, "getpass", lambda prompt: next(answers))

    with pytest.raises(seed.SeedError):
        seed.resolve_password()


def test_no_password_and_no_terminal_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seed.sys, "stdin", io.StringIO(""))

    with pytest.raises(seed.SeedError):
        seed.resolve_password()


def test_password_cannot_be_passed_on_the_command_line() -> None:
    with pytest.raises(SystemExit):
        seed.parse_args(["--password", SEED_PASSWORD])


def test_default_employees_carry_no_credentials() -> None:
    assert all(len(entry) == 2 for entry in seed.DEFAULT_TEST_EMPLOYEES)
    assert all(email.endswith("@example.com") for _, email in seed.DEFAULT_TEST_EMPLOYEES)


# --- Command-line run -----------------------------------------------------------


async def test_run_seeds_defaults_and_never_reveals_the_password(
    seed_uses_test_database: None,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv(seed.PASSWORD_ENV_VAR, SEED_PASSWORD)
    caplog.set_level(logging.DEBUG)

    assert await seed.run([]) == 0
    assert await seed.run([]) == 0  # second run changes nothing

    output = capsys.readouterr()
    assert await count_employees(db) == len(seed.DEFAULT_TEST_EMPLOYEES)
    assert "employee1@example.com: created" in output.out
    assert "employee1@example.com: already exists, unchanged" in output.out
    assert SEED_PASSWORD not in output.out + output.err + caplog.text
    assert "$argon2" not in output.out + output.err


async def test_run_reports_a_bad_password_without_echoing_it(
    seed_uses_test_database: None,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(seed.PASSWORD_ENV_VAR, "tooshort")

    assert await seed.run([]) == 1

    output = capsys.readouterr()
    assert "tooshort" not in output.out + output.err
    assert await count_employees(db) == 0


async def test_seeded_employee_can_log_in(
    seed_uses_test_database: None, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(seed.PASSWORD_ENV_VAR, SEED_PASSWORD)
    await seed.run(["--email", "new.hire@example.com", "--name", "New Hire"])

    response = await client.post(
        "/api/v1/auth/login", json={"email": "new.hire@example.com", "password": SEED_PASSWORD}
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "New Hire"
