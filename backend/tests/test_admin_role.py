"""scripts/admin_role.py: the only way to grant or revoke the Office Administrator role.

Runs against the test database (its target checks are those of calendar_sync_retry.py,
tested in test_calendar_sync_retry.py).
"""

import asyncio
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import Employee
from tests.conftest import EmployeeFactory

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import admin_role  # noqa: E402
from admin_role import EXIT_NOTHING, EXIT_OK, EXIT_REFUSED, parse_args, run  # noqa: E402

EMAIL = "future.admin@example.com"
REASON = "Office manager for the pilot"


@pytest.fixture
async def person(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email=EMAIL, full_name="Future Admin")


async def state(engine: AsyncEngine) -> tuple[list[tuple], list[tuple]]:
    async with engine.connect() as connection:
        roles = (
            await connection.execute(text("SELECT email, role FROM employees ORDER BY email"))
        ).all()
        audit = (
            await connection.execute(
                text(
                    "SELECT actor_id, action, target_type, target_id, reason, detail"
                    " FROM admin_audit ORDER BY created_at"
                )
            )
        ).all()
    return roles, audit


async def call(engine: AsyncEngine, action: str, apply: bool, email: str = EMAIL, **kw: str):  # noqa: ANN201
    out: list[str] = []
    code = await run(
        engine,
        action=action,
        email=email,
        reason=kw.get("reason", REASON),
        apply=apply,
        out=out.append,
    )
    return code, out


async def test_a_dry_run_changes_nothing(engine: AsyncEngine, person: Employee) -> None:
    before = await state(engine)
    code, out = await call(engine, "grant", apply=False)
    assert code == EXIT_OK
    assert out[-1] == "DRY RUN  would change role employee -> admin. Add --apply."
    assert await state(engine) == before


async def test_grant_sets_the_role_and_writes_one_audit_row_together(
    engine: AsyncEngine, person: Employee
) -> None:
    code, out = await call(engine, "grant", apply=True, email="  FUTURE.Admin@Example.com ")

    assert code == EXIT_OK, out
    roles, audit = await state(engine)
    assert roles == [(EMAIL, "admin")]
    assert len(audit) == 1
    actor, action, target_type, target_id, reason, detail = audit[0]
    assert (actor, action, target_type, target_id, reason) == (
        None,
        "role.grant",
        "employee",
        person.id,
        REASON,
    )
    assert detail == {"role": {"from": "employee", "to": "admin"}, "by": "scripts/admin_role.py"}
    assert out[-1] == "DONE  role employee -> admin, with one audit entry."


async def test_revoke_reverses_it_with_its_own_audit_row(
    engine: AsyncEngine, person: Employee
) -> None:
    await call(engine, "grant", apply=True)
    code, _ = await call(engine, "revoke", apply=True, reason="Left the office team")

    assert code == EXIT_OK
    roles, audit = await state(engine)
    assert roles == [(EMAIL, "employee")]
    assert [(row[1], row[4]) for row in audit] == [
        ("role.grant", REASON),
        ("role.revoke", "Left the office team"),
    ]


async def test_nothing_to_do_writes_nothing(engine: AsyncEngine, person: Employee) -> None:
    assert (await call(engine, "revoke", apply=True))[0] == EXIT_NOTHING
    await call(engine, "grant", apply=True)
    assert (await call(engine, "grant", apply=True))[0] == EXIT_NOTHING
    assert len((await state(engine))[1]) == 1


async def test_an_unknown_email_is_refused(engine: AsyncEngine, person: Employee) -> None:
    code, out = await call(engine, "grant", apply=True, email="nobody@example.com")
    assert code == EXIT_REFUSED
    assert out[-1] == "STOP  no employee has that email address. Nothing was written."
    assert (await state(engine))[1] == []


async def test_a_deactivated_account_cannot_be_made_admin(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    await make_employee(email=EMAIL, is_active=False)
    code, _ = await call(engine, "grant", apply=True)
    assert code == EXIT_REFUSED
    assert await state(engine) == ([(EMAIL, "employee")], [])


async def test_a_wildcard_email_matches_nothing(engine: AsyncEngine, person: Employee) -> None:
    code, _ = await call(engine, "grant", apply=True, email="%@example.com")
    assert code == EXIT_REFUSED


async def test_an_audit_row_the_database_refuses_undoes_the_role_change(
    engine: AsyncEngine, person: Employee
) -> None:
    code, out = await call(engine, "grant", apply=True, reason="x" * 301)  # > 300: refused
    assert code == 3, out
    assert await state(engine) == ([(EMAIL, "employee")], [])


async def test_a_database_not_at_0012_is_refused(
    engine: AsyncEngine, person: Employee, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(admin_role, "KNOWN_REVISIONS", ("0011",))
    code, out = await call(engine, "grant", apply=True)
    assert code == EXIT_REFUSED
    assert "not one of 0011" in out[-1]
    assert (await state(engine))[1] == []


async def test_two_grants_at_once_make_one_change(engine: AsyncEngine, person: Employee) -> None:
    results = await asyncio.gather(
        call(engine, "grant", apply=True), call(engine, "grant", apply=True)
    )
    assert sorted(code for code, _ in results) == [EXIT_OK, EXIT_NOTHING]
    assert len((await state(engine))[1]) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["grant", "--email", EMAIL],  # no reason
        ["grant", "--email", EMAIL, "--reason", "no"],  # too short
        ["promote", "--email", EMAIL, "--reason", REASON],
        ["grant", "--reason", REASON],  # no email
    ],
)
def test_arguments_are_checked(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)


def test_neon_and_remote_databases_are_refused_before_connecting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "pw-marker-91c"
    monkeypatch.setattr(
        admin_role,
        "load_database_url",
        lambda: f"postgresql+asyncpg://u:{secret}@ep-x.eu-central-1.aws.neon.tech:5432/db",
    )
    assert admin_role.main(["grant", "--email", EMAIL, "--reason", REASON]) == EXIT_REFUSED
    printed = capsys.readouterr().out
    assert "nothing was connected to" in printed
    assert secret not in printed
