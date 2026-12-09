"""Login, logout, current employee, and session handling."""

import asyncio
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app import seed
from app.auth import password_login, sessions
from app.auth.passwords import verify_password
from app.auth.sessions import COOKIE_NAME
from app.db import get_session
from app.main import app
from app.models import AuthSession, Employee
from tests.conftest import TEST_PASSWORD, ClientFactory, EmployeeFactory, SettingsSetter

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"

EMAIL = "layla@example.com"
CREDENTIALS = {"email": EMAIL, "password": TEST_PASSWORD}
NEW_PASSWORD = "a-brand-new-password-789"
INVALID = {"detail": "Invalid email or password"}
NOT_AUTHENTICATED = {"detail": "Not authenticated"}


# --- Login ------------------------------------------------------------------


async def test_login_succeeds_and_returns_the_employee(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()

    response = await client.post(LOGIN, json=CREDENTIALS)

    assert response.status_code == 200
    assert response.json() == {
        "id": str(employee.id),
        "full_name": "Layla Test",
        "email": EMAIL,
        "role": "employee",
    }


async def test_login_sets_a_hardened_session_cookie(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()

    response = await client.post(LOGIN, json=CREDENTIALS)

    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=43200"):
        assert attribute in cookie


async def test_secure_flag_and_lifetime_follow_configuration(
    client: AsyncClient, make_employee: EmployeeFactory, use_settings: SettingsSetter
) -> None:
    await make_employee()
    use_settings(session_cookie_secure=False, session_hours=1)

    response = await client.post(LOGIN, json=CREDENTIALS)

    cookie = response.headers["set-cookie"]
    assert "Secure" not in cookie
    assert "Max-Age=3600" in cookie
    assert "HttpOnly" in cookie


async def test_sessions_work_at_the_maximum_lifetime_of_168_hours(
    client: AsyncClient,
    make_employee: EmployeeFactory,
    use_settings: SettingsSetter,
    db: AsyncSession,
) -> None:
    await make_employee()
    use_settings(session_hours=168)

    response = await client.post(LOGIN, json=CREDENTIALS)

    assert response.status_code == 200
    assert "Max-Age=604800" in response.headers["set-cookie"]
    expires_at = await db.scalar(select(AuthSession.expires_at))
    expected = datetime.now(UTC) + timedelta(hours=168)
    assert abs(expires_at - expected) < timedelta(minutes=1)
    assert (await client.get(ME)).status_code == 200


@pytest.mark.parametrize("email", ["layla\x00@example.com", "\x00\x00\x00", EMAIL + "\x00"])
async def test_a_nul_character_in_the_email_is_a_422_before_any_database_work(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession, email: str
) -> None:
    # Without this check the email lookup failed in PostgreSQL with a 500.
    await make_employee()

    response = await client.post(LOGIN, json={"email": email, "password": TEST_PASSWORD})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]
    assert "set-cookie" not in response.headers
    # Refused during request validation: not even a throttle attempt was recorded.
    assert await db.scalar(text("SELECT count(*) FROM login_throttles")) == 0
    assert await db.scalar(select(func.count()).select_from(AuthSession)) == 0


async def test_login_ignores_email_case_and_surrounding_spaces(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()

    response = await client.post(
        LOGIN, json={"email": "  Layla@Example.COM ", "password": TEST_PASSWORD}
    )

    assert response.status_code == 200


async def test_login_never_returns_password_data(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()

    response = await client.post(LOGIN, json=CREDENTIALS)

    assert "password" not in response.text
    assert employee.password_hash not in response.text


async def test_wrong_password_is_rejected(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()

    response = await client.post(LOGIN, json={"email": EMAIL, "password": "wrong-password"})

    assert response.status_code == 401
    assert response.json() == INVALID
    assert "set-cookie" not in response.headers


async def test_unknown_email_is_rejected_with_the_same_message(client: AsyncClient) -> None:
    response = await client.post(
        LOGIN, json={"email": "nobody@example.com", "password": TEST_PASSWORD}
    )

    assert response.status_code == 401
    assert response.json() == INVALID


async def test_inactive_employee_cannot_log_in(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee(is_active=False)

    response = await client.post(LOGIN, json=CREDENTIALS)

    assert response.status_code == 401
    assert response.json() == INVALID  # does not reveal that the account exists
    assert "set-cookie" not in response.headers


async def test_employee_without_a_password_cannot_log_in(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee(password=None)

    response = await client.post(LOGIN, json={"email": EMAIL, "password": "anything-at-all"})

    assert response.status_code == 401


async def test_login_rejects_missing_or_oversized_fields(client: AsyncClient) -> None:
    assert (await client.post(LOGIN, json={"email": EMAIL})).status_code == 422
    assert (await client.post(LOGIN, json={"email": EMAIL, "password": ""})).status_code == 422
    too_long = {"email": EMAIL, "password": "x" * 2000}
    assert (await client.post(LOGIN, json=too_long)).status_code == 422


# --- Current employee and protected access -----------------------------------


async def test_me_requires_authentication(client: AsyncClient) -> None:
    response = await client.get(ME)

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_me_rejects_an_unknown_session_token(client: AsyncClient) -> None:
    client.cookies.set(COOKIE_NAME, "not-a-real-session-token")

    response = await client.get(ME)

    assert response.status_code == 401


async def test_me_returns_the_logged_in_employee(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)

    response = await client.get(ME)

    assert response.status_code == 200
    assert response.json() == {
        "id": str(employee.id),
        "full_name": "Layla Test",
        "email": EMAIL,
        "role": "employee",
    }


async def test_each_employee_sees_only_their_own_identity(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()
    await make_employee(email="omar@example.com", full_name="Omar Test")
    await client.post(LOGIN, json={"email": "omar@example.com", "password": TEST_PASSWORD})

    response = await client.get(ME)

    assert response.json()["email"] == "omar@example.com"


async def test_deactivating_an_employee_ends_their_access_immediately(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    employee = await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    assert (await client.get(ME)).status_code == 200

    employee.is_active = False
    await db.commit()

    assert (await client.get(ME)).status_code == 401


async def count_sessions(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(AuthSession))


async def test_reactivation_does_not_bring_old_sessions_back(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    employee = await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)

    employee.is_active = False
    await db.commit()
    assert await count_sessions(db) == 0  # deleted, not just hidden
    employee.is_active = True
    await db.commit()

    assert (await client.get(ME)).status_code == 401


async def test_deactivation_by_direct_sql_revokes_sessions(
    make_client: ClientFactory, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    """Operators deactivate employees with SQL, so the database must enforce it."""
    employee = await make_employee()
    await make_employee(email="omar@example.com", full_name="Omar Test")
    layla = await make_client(logged_in_as=EMAIL)
    omar = await make_client(logged_in_as="omar@example.com")

    for active in ("false", "true"):
        await db.execute(
            text(f"UPDATE employees SET is_active = {active} WHERE id = :id"), {"id": employee.id}
        )
        await db.commit()

    assert (await layla.get(ME)).status_code == 401
    assert (await omar.get(ME)).status_code == 200  # other employees are unaffected


async def test_reactivation_clears_sessions_created_while_inactive(
    make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    """Covers a login that raced the deactivation and left a row behind."""
    employee = await make_employee(is_active=False)
    token = await sessions.create_session(db, employee, timedelta(hours=1))
    await db.commit()

    employee.is_active = True
    await db.commit()

    assert await sessions.get_session_employee(db, token) is None


async def test_password_reset_ends_existing_sessions(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    stolen_token = client.cookies[COOKIE_NAME]

    await seed.seed_employees(db, [("Layla Test", EMAIL)], NEW_PASSWORD, reset_password=True)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
        cookies={COOKIE_NAME: stolen_token},
    ) as attacker:
        assert (await attacker.get(ME)).status_code == 401
    assert (await client.post(LOGIN, json=CREDENTIALS)).status_code == 401  # old password
    new_login = await client.post(LOGIN, json={"email": EMAIL, "password": NEW_PASSWORD})
    assert new_login.status_code == 200
    assert (await client.get(ME)).status_code == 200


async def test_other_employee_changes_keep_sessions(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    """Only activation changes and password resets sign people out."""
    employee = await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)

    employee.full_name = "Layla Renamed"
    await db.commit()
    await db.execute(  # e.g. the automatic rehash on login rewrites the hash
        update(Employee)
        .where(Employee.id == employee.id)
        .values(password_hash=employee.password_hash)
    )
    await db.commit()

    assert (await client.get(ME)).status_code == 200


async def test_password_rehash_on_login_keeps_other_devices_signed_in(
    make_client: ClientFactory,
    make_employee: EmployeeFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    employee = await make_employee()
    original_hash = employee.password_hash
    first_device = await make_client(logged_in_as=EMAIL)
    monkeypatch.setattr(password_login, "needs_rehash", lambda _hash: True)

    await make_client(logged_in_as=EMAIL)  # second login rehashes the password

    stored_hash = await db.scalar(
        select(Employee.password_hash).execution_options(populate_existing=True)
    )
    assert stored_hash != original_hash  # the rehash really happened
    assert verify_password(TEST_PASSWORD, stored_hash)
    assert (await first_device.get(ME)).status_code == 200
    assert await count_sessions(db) == 2


# --- No database connection held during Argon2 ----------------------------------


@pytest.mark.parametrize(
    ("credentials", "expected_status"),
    [
        (CREDENTIALS, 200),
        ({"email": EMAIL, "password": "not-the-right-password"}, 401),
        ({"email": "nobody@example.com", "password": TEST_PASSWORD}, 401),
    ],
    ids=["correct-password", "wrong-password", "unknown-email"],
)
async def test_login_holds_no_database_connection_while_hashing(
    client: AsyncClient,
    make_employee: EmployeeFactory,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    credentials: dict[str, str],
    expected_status: int,
) -> None:
    await make_employee()
    pool = engine.sync_engine.pool
    checked_out_while_hashing: list[int] = []
    real_verify = password_login.verify_password

    def recording_verify(password: str, password_hash: str) -> bool:
        checked_out_while_hashing.append(pool.checkedout())
        return real_verify(password, password_hash)

    monkeypatch.setattr(password_login, "verify_password", recording_verify)

    response = await client.post(LOGIN, json=credentials)

    assert response.status_code == expected_status
    assert checked_out_while_hashing == [0]
    if expected_status == 401:
        assert response.json() == INVALID  # same generic answer either way


async def test_login_rehash_also_runs_without_a_database_connection(
    client: AsyncClient,
    make_employee: EmployeeFactory,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await make_employee()
    pool = engine.sync_engine.pool
    checked_out_while_rehashing: list[int] = []
    real_hash = password_login.hash_password

    def recording_hash(password: str) -> str:
        checked_out_while_rehashing.append(pool.checkedout())
        return real_hash(password)

    monkeypatch.setattr(password_login, "needs_rehash", lambda _hash: True)
    monkeypatch.setattr(password_login, "hash_password", recording_hash)

    assert (await client.post(LOGIN, json=CREDENTIALS)).status_code == 200
    assert checked_out_while_rehashing == [0]


async def test_a_slow_password_check_does_not_starve_other_requests(
    test_database_url: str,
    make_employee: EmployeeFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a one-connection pool, a signed-in request still succeeds mid-login."""
    employee = await make_employee()
    token = await sessions.create_session(db, employee, timedelta(hours=1))
    await db.commit()
    one_connection = create_async_engine(
        test_database_url, pool_size=1, max_overflow=0, pool_timeout=2
    )

    async def one_connection_session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(one_connection, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = one_connection_session
    checking, release = pause_password_check(monkeypatch)
    try:
        async with (
            AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as browser,
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url="https://test",
                cookies={COOKIE_NAME: token},
            ) as signed_in,
        ):
            login = asyncio.create_task(browser.post(LOGIN, json=CREDENTIALS))
            try:
                assert await asyncio.to_thread(checking.wait, 10)  # login is mid-Argon2
                me = await signed_in.get(ME)
            finally:
                release.set()
                login_response = await asyncio.wait_for(login, 10)
    finally:
        app.dependency_overrides.pop(get_session, None)
        await one_connection.dispose()

    assert me.status_code == 200
    assert login_response.status_code == 200


# --- Concurrent login and password reset --------------------------------------


def pause_password_check(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[threading.Event, threading.Event]:
    """Make login's Argon2 check wait until released; returns (checking, release)."""
    checking, release = threading.Event(), threading.Event()
    real_verify = password_login.verify_password

    def paused_verify(password: str, password_hash: str) -> bool:
        checking.set()
        release.wait(timeout=10)
        return real_verify(password, password_hash)

    monkeypatch.setattr(password_login, "verify_password", paused_verify)
    return checking, release


async def test_password_reset_during_a_login_rejects_the_old_password(
    make_client: ClientFactory,
    make_employee: EmployeeFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reset commits after login checked the old password but before it made a session."""
    await make_employee()
    client = await make_client()
    checking, release = pause_password_check(monkeypatch)

    login = asyncio.create_task(client.post(LOGIN, json=CREDENTIALS))
    assert await asyncio.to_thread(checking.wait, 10)  # old password is being checked
    await seed.seed_employees(db, [("Layla Test", EMAIL)], NEW_PASSWORD, reset_password=True)
    release.set()
    response = await login

    assert response.status_code == 401
    assert response.json() == INVALID
    assert "set-cookie" not in response.headers
    assert await count_sessions(db) == 0


async def test_deactivation_during_a_login_rejects_it(
    make_client: ClientFactory,
    make_employee: EmployeeFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    employee = await make_employee()
    client = await make_client()
    checking, release = pause_password_check(monkeypatch)

    login = asyncio.create_task(client.post(LOGIN, json=CREDENTIALS))
    assert await asyncio.to_thread(checking.wait, 10)
    employee.is_active = False
    await db.commit()
    release.set()

    assert (await login).status_code == 401
    assert await count_sessions(db) == 0


async def test_password_reset_waits_for_an_in_flight_login_then_revokes_its_session(
    make_client: ClientFactory,
    make_employee: EmployeeFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The login already holds the employee lock when the reset arrives."""
    await make_employee()
    client = await make_client()
    holding_lock, release = asyncio.Event(), asyncio.Event()
    real_create_session = sessions.create_session

    async def paused_create_session(*args: object) -> str:
        holding_lock.set()
        await release.wait()
        return await real_create_session(*args)

    monkeypatch.setattr(sessions, "create_session", paused_create_session)

    login = asyncio.create_task(client.post(LOGIN, json=CREDENTIALS))
    await asyncio.wait_for(holding_lock.wait(), 10)
    reset = asyncio.create_task(
        seed.seed_employees(db, [("Layla Test", EMAIL)], NEW_PASSWORD, reset_password=True)
    )
    try:
        await asyncio.sleep(0.5)
        reset_waited_for_login = not reset.done()
    finally:
        release.set()  # never leave the paused login holding its transaction open
        login_response = await asyncio.wait_for(login, 10)
        await asyncio.wait_for(reset, 10)

    assert reset_waited_for_login  # blocked on the login's row lock, not interleaved with it
    assert login_response.status_code == 200  # the login finished first ...

    assert (await client.get(ME)).status_code == 401  # ... and the reset then revoked it
    assert await count_sessions(db) == 0


async def test_expired_session_is_rejected(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)

    await db.execute(
        update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()

    assert (await client.get(ME)).status_code == 401


# --- Logout and session storage ---------------------------------------------


async def test_logout_clears_the_cookie_and_ends_access(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)

    response = await client.post(LOGOUT)

    assert response.status_code == 204
    assert COOKIE_NAME not in client.cookies
    assert (await client.get(ME)).status_code == 401


async def test_logout_invalidates_the_token_on_the_server(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    """A copy of the cookie taken before logout must stop working afterwards."""
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    stolen_token = client.cookies[COOKIE_NAME]

    await client.post(LOGOUT)

    assert await db.scalar(select(func.count()).select_from(AuthSession)) == 0
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
        cookies={COOKIE_NAME: stolen_token},
    ) as attacker:
        assert (await attacker.get(ME)).status_code == 401


async def test_logout_only_ends_the_current_session(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    first_device_token = client.cookies[COOKIE_NAME]
    client.cookies.clear()
    await client.post(LOGIN, json=CREDENTIALS)  # second device

    await client.post(LOGOUT)

    client.cookies.set(COOKIE_NAME, first_device_token)
    assert (await client.get(ME)).status_code == 200


async def test_logout_without_a_session_is_harmless(client: AsyncClient) -> None:
    response = await client.post(LOGOUT)

    assert response.status_code == 204


async def test_session_token_is_stored_only_as_a_hash(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    token = client.cookies[COOKIE_NAME]

    stored = await db.scalar(select(AuthSession.token_hash))

    assert stored != token
    assert len(stored) == 64


async def test_password_is_stored_only_as_an_argon2_hash(
    make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()

    stored = await db.scalar(select(Employee.password_hash))

    assert stored.startswith("$argon2id$")
    assert TEST_PASSWORD not in stored


async def test_login_removes_expired_sessions(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    await client.post(LOGIN, json=CREDENTIALS)
    await db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
    await db.commit()

    await client.post(LOGIN, json=CREDENTIALS)

    assert await db.scalar(select(func.count()).select_from(AuthSession)) == 1
