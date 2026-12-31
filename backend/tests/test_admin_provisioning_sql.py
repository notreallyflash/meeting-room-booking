"""The owner's Neon SQL for granting and revoking the Office Administrator role
(DEPLOYMENT.md, section 12, P1 to P4 and the revoke), run exactly as documented, on the
test database only.

The SQL blocks are read from DEPLOYMENT.md itself, so the document and this test cannot
drift apart: any edit to them is tested here.
"""

import re
from pathlib import Path
from typing import NamedTuple

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import ClientFactory, EmployeeFactory

DEPLOYMENT = Path(__file__).resolve().parents[2] / "DEPLOYMENT.md"
DOCUMENTED_EMAIL = "person@example.com"  # the placeholder in the documented SQL
GRANT_REASON = "First Office Administrator for the pilot"
GRANT_DETAIL = {"role": {"from": "employee", "to": "admin"}, "by": "Neon SQL editor"}


class Section12(NamedTuple):
    context: list[str]  # P1, read-only
    identify: str  # P2, read-only
    grant: str  # P3
    verify: list[str]  # P4, read-only
    revoke: str


def section_12_sql() -> list[str]:
    content = DEPLOYMENT.read_text(encoding="utf-8").replace("\r\n", "\n")
    section = content.split("## 12. Office Administrators", 1)[1]
    return [block.strip() for block in re.findall(r"```sql\n(.*?)```", section, re.S)]


def statements(block: str) -> list[str]:
    """The block's statements, comments removed, in order."""
    lines = [line for line in block.splitlines() if not line.lstrip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def section_12() -> Section12:
    context, identify, grant, verify, revoke = section_12_sql()
    [identify_sql] = statements(identify)
    [grant_sql] = statements(grant)
    [revoke_sql] = statements(revoke)
    return Section12(statements(context), identify_sql, grant_sql, statements(verify), revoke_sql)


def one_line(sql: str) -> str:
    return " ".join(sql.split())


def test_section_12_documents_the_read_only_checks_one_grant_and_one_revoke() -> None:
    sql = section_12()
    assert [one_line(s) for s in sql.context] == [
        "SELECT version_num FROM alembic_version",
        "SELECT role, count(*) FROM employees GROUP BY role",
        "SELECT count(*) AS audit_rows FROM admin_audit",
    ]
    assert one_line(sql.identify).startswith(
        "SELECT id, full_name, role, is_active, password_hash IS NOT NULL AS has_password"
        " FROM employees"
    )
    assert "'role.grant'" in sql.grant and "SET role = 'admin'" in sql.grant
    assert "'role.revoke'" in sql.revoke and "SET role = 'employee'" in sql.revoke
    assert len(sql.verify) == 2
    for statement in (sql.identify, sql.grant, sql.verify[1], sql.revoke):
        assert DOCUMENTED_EMAIL in statement
    # The read-only blocks only read.
    for statement in (*sql.context, sql.identify, *sql.verify):
        assert one_line(statement).startswith("SELECT ")
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP)\b", statement, re.I)
    # The grant and revoke each change the role and write its audit row in ONE statement.
    for statement in (sql.grant, sql.revoke):
        assert one_line(statement).startswith("WITH changed AS ( UPDATE employees SET role")
        assert "INSERT INTO admin_audit" in statement
        assert one_line(statement).endswith("FROM changed")
    # The guards that make each statement change only the intended account, and only once.
    grant, revoke = one_line(sql.grant), one_line(sql.revoke)
    assert (
        f"WHERE email = lower('{DOCUMENTED_EMAIL}') AND role = 'employee' AND is_active"
        " RETURNING id )" in grant
    )
    assert f"WHERE email = lower('{DOCUMENTED_EMAIL}') AND role = 'admin' RETURNING id )" in revoke


def test_no_documented_sql_selects_a_password_hash() -> None:
    for block in section_12_sql():
        for statement in statements(block):
            # Only the boolean: never the hash itself.
            rest = one_line(statement).replace("password_hash IS NOT NULL AS has_password", "")
            assert "password_hash" not in rest


async def run(engine: AsyncEngine, sql: str) -> tuple[list[tuple], int]:
    async with engine.begin() as connection:
        result = await connection.execute(text(sql))
        rows = [tuple(row) for row in result.all()] if result.returns_rows else []
        return rows, result.rowcount


async def audit(engine: AsyncEngine) -> list[tuple]:
    async with engine.connect() as connection:
        found = await connection.execute(
            text(
                "SELECT actor_id, action, target_type, target_id, reason, detail"
                " FROM admin_audit ORDER BY created_at"
            )
        )
        return [tuple(row) for row in found]


async def roles(engine: AsyncEngine) -> dict[str, str]:
    async with engine.connect() as connection:
        found = await connection.execute(text("SELECT email, role FROM employees"))
        return dict(tuple(row) for row in found)


async def test_the_documented_procedure_works_exactly_as_written(
    engine: AsyncEngine, make_employee: EmployeeFactory, make_client: ClientFactory
) -> None:
    sql = section_12()
    person = await make_employee(email=DOCUMENTED_EMAIL, full_name="Fictitious Person")
    await make_employee(email="bystander@example.com", full_name="Bystander")
    signed_in: AsyncClient = await make_client(DOCUMENTED_EMAIL)
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 403

    # P1: the read-only context.
    revision, by_role, audit_rows = [(await run(engine, s))[0] for s in sql.context]
    # The test database is at the newest migration. DEPLOYMENT.md says 0012 because that
    # is where production is; 0013 changes nothing this procedure reads or writes.
    assert revision == [("0013",)]
    assert by_role == [("employee", 2)]
    assert audit_rows == [(0,)]

    # P2: one row, and whether a password is set, never the hash.
    found, _ = await run(engine, sql.identify)
    assert found == [(person.id, "Fictitious Person", "employee", True, True)]

    # P3
    _, inserted = await run(engine, sql.grant)

    assert inserted == 1  # "INSERT 0 1"
    assert await roles(engine) == {DOCUMENTED_EMAIL: "admin", "bystander@example.com": "employee"}
    [entry] = await audit(engine)
    assert entry == (None, "role.grant", "employee", person.id, GRANT_REASON, GRANT_DETAIL)

    # P4: what the owner reads afterwards.
    by_role_after, _ = await run(engine, sql.verify[0])
    assert sorted(by_role_after) == [("admin", 1), ("employee", 1)]
    [(action, by_operator, reason, detail, _created_at, right_account)], _ = await run(
        engine, sql.verify[1]
    )
    assert (action, by_operator, reason, detail, right_account) == (
        "role.grant",
        True,
        GRANT_REASON,
        GRANT_DETAIL,
        True,
    )

    # The same session, at its next request: the role is read from the database.
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 200
    bystander = await make_client("bystander@example.com")
    assert (await bystander.get("/api/v1/admin/bookings")).status_code == 403

    # A repeated P3 (the recovery for an unknown outcome) changes and audits nothing.
    _, again = await run(engine, sql.grant)
    assert again == 0  # "INSERT 0 0"
    assert len(await audit(engine)) == 1

    _, revoked = await run(engine, sql.revoke)

    assert revoked == 1
    assert (await roles(engine))[DOCUMENTED_EMAIL] == "employee"
    entries = await audit(engine)
    assert [row[1] for row in entries] == ["role.grant", "role.revoke"]  # the grant remains
    assert entries[1][4] == "No longer the office manager"
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 403


async def test_the_documented_identification_reports_an_account_without_a_password(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    person = await make_employee(email=DOCUMENTED_EMAIL, full_name="No Password", password=None)

    found, _ = await run(engine, section_12().identify)

    assert found == [(person.id, "No Password", "employee", True, False)]


async def test_the_documented_grant_changes_nothing_for_a_deactivated_account(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    await make_employee(email=DOCUMENTED_EMAIL, is_active=False)

    _, inserted = await run(engine, section_12().grant)

    assert inserted == 0
    assert await roles(engine) == {DOCUMENTED_EMAIL: "employee"}
    assert await audit(engine) == []


async def test_the_documented_grant_changes_nothing_when_no_account_matches(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    await make_employee(email="someone.else@example.com")

    _, inserted = await run(engine, section_12().grant)

    assert inserted == 0
    assert await roles(engine) == {"someone.else@example.com": "employee"}
    assert await audit(engine) == []
