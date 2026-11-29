"""Checks that PostgreSQL is reachable and that Alembic migrations run."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Employee


async def test_postgres_is_reachable(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        version = await connection.scalar(text("SHOW server_version_num"))

    assert int(version) >= 160000


def test_migrations_apply_revert_and_match_models(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)  # fails if models and migrations have drifted apart
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


async def test_employee_defaults_are_set_by_the_database(db: AsyncSession) -> None:
    await db.execute(
        text("INSERT INTO employees (full_name, email) VALUES ('Raw Insert', 'raw@example.com')")
    )
    row = (await db.execute(text("SELECT * FROM employees"))).mappings().one()

    assert row["id"] is not None
    assert row["is_active"] is True
    assert row["password_hash"] is None
    assert row["created_at"] == row["updated_at"]
    assert row["created_at"].tzinfo is not None


async def test_employee_email_must_be_unique(db: AsyncSession) -> None:
    db.add(Employee(full_name="First", email="same@example.com"))
    await db.commit()

    db.add(Employee(full_name="Second", email="same@example.com"))
    with pytest.raises(IntegrityError):
        await db.commit()


async def test_employee_email_must_be_lowercase_in_the_database(db: AsyncSession) -> None:
    db.add(Employee(full_name="Mixed Case", email="Mixed@Example.com"))

    with pytest.raises(IntegrityError):
        await db.commit()


async def test_updated_at_changes_when_an_employee_is_modified(db: AsyncSession) -> None:
    employee = Employee(full_name="Before", email="change@example.com")
    db.add(employee)
    await db.commit()
    await db.refresh(employee)
    created_at, first_updated_at = employee.created_at, employee.updated_at

    employee.full_name = "After"
    await db.commit()
    await db.refresh(employee)

    assert employee.created_at == created_at
    assert employee.updated_at > first_updated_at
