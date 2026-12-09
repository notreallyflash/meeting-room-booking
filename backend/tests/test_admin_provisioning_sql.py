"""The owner's Neon SQL for granting and revoking the Office Administrator role
(DEPLOYMENT.md, section 12), run exactly as documented, on the test database only.

The SQL blocks are read from DEPLOYMENT.md itself, so the document and this test cannot
drift apart: any edit to them is tested here.
"""

import re
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import ClientFactory, EmployeeFactory

DEPLOYMENT = Path(__file__).resolve().parents[2] / "DEPLOYMENT.md"
DOCUMENTED_EMAIL = "person@example.com"  # the placeholder in the documented SQL


def section_12_sql() -> list[str]:
    content = DEPLOYMENT.read_text(encoding="utf-8").replace("\r\n", "\n")
    section = content.split("## 12. Office Administrators", 1)[1]
    return [block.strip() for block in re.findall(r"```sql\n(.*?)```", section, re.S)]


def statements(block: str) -> list[str]:
    """The block's statements, comments removed, in order."""
    lines = [line for line in block.splitlines() if not line.lstrip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def test_section_12_documents_one_read_one_grant_and_one_revoke() -> None:
    grant_block, revoke_block = section_12_sql()
    read, grant = statements(grant_block)
    [revoke] = statements(revoke_block)
    assert read.startswith("SELECT id, full_name, role, is_active FROM employees")
    assert "'role.grant'" in grant and "SET role = 'admin'" in grant
    assert "'role.revoke'" in revoke and "SET role = 'employee'" in revoke
    for sql in (read, grant, revoke):
        assert DOCUMENTED_EMAIL in sql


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


async def test_the_documented_grant_and_revoke_work_exactly_as_written(
    engine: AsyncEngine, make_employee: EmployeeFactory, make_client: ClientFactory
) -> None:
    grant_block, revoke_block = section_12_sql()
    read, grant = statements(grant_block)
    [revoke] = statements(revoke_block)
    person = await make_employee(email=DOCUMENTED_EMAIL, full_name="Fictitious Person")
    await make_employee(email="bystander@example.com", full_name="Bystander")
    signed_in: AsyncClient = await make_client(DOCUMENTED_EMAIL)
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 403

    found, _ = await run(engine, read)
    assert found == [(person.id, "Fictitious Person", "employee", True)]

    _, inserted = await run(engine, grant)

    assert inserted == 1  # "INSERT 0 1"
    assert await roles(engine) == {DOCUMENTED_EMAIL: "admin", "bystander@example.com": "employee"}
    [entry] = await audit(engine)
    assert entry == (
        None,
        "role.grant",
        "employee",
        person.id,
        "Office manager for the pilot",
        {"role": {"from": "employee", "to": "admin"}, "by": "Neon SQL editor"},
    )
    # The same session, at its next request: the role is read from the database.
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 200
    bystander = await make_client("bystander@example.com")
    assert (await bystander.get("/api/v1/admin/bookings")).status_code == 403

    _, again = await run(engine, grant)
    assert again == 0  # "INSERT 0 0": already an admin, nothing changed or audited
    assert len(await audit(engine)) == 1

    _, revoked = await run(engine, revoke)

    assert revoked == 1
    assert (await roles(engine))[DOCUMENTED_EMAIL] == "employee"
    entries = await audit(engine)
    assert [row[1] for row in entries] == ["role.grant", "role.revoke"]  # the grant remains
    assert entries[1][4] == "No longer the office manager"
    assert (await signed_in.get("/api/v1/admin/bookings")).status_code == 403


async def test_the_documented_grant_changes_nothing_for_a_deactivated_account(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    _, grant = statements(section_12_sql()[0])
    await make_employee(email=DOCUMENTED_EMAIL, is_active=False)

    _, inserted = await run(engine, grant)

    assert inserted == 0
    assert await roles(engine) == {DOCUMENTED_EMAIL: "employee"}
    assert await audit(engine) == []


async def test_the_documented_grant_changes_nothing_when_no_account_matches(
    engine: AsyncEngine, make_employee: EmployeeFactory
) -> None:
    _, grant = statements(section_12_sql()[0])
    await make_employee(email="someone.else@example.com")

    _, inserted = await run(engine, grant)

    assert inserted == 0
    assert await roles(engine) == {"someone.else@example.com": "employee"}
    assert await audit(engine) == []
