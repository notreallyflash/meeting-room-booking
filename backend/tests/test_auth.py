"""Login, logout, current employee, and session handling."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.sessions import COOKIE_NAME
from app.config import get_settings
from app.main import app
from app.models import AuthSession, Employee
from tests.conftest import TEST_PASSWORD, EmployeeFactory

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"

EMAIL = "layla@example.com"
CREDENTIALS = {"email": EMAIL, "password": TEST_PASSWORD}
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
    client: AsyncClient, make_employee: EmployeeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    await make_employee()
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("SESSION_HOURS", "1")
    get_settings.cache_clear()
    try:
        response = await client.post(LOGIN, json=CREDENTIALS)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()

    cookie = response.headers["set-cookie"]
    assert "Secure" not in cookie
    assert "Max-Age=3600" in cookie
    assert "HttpOnly" in cookie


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
