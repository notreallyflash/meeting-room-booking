"""Checks that PostgreSQL is reachable and that Alembic migrations run."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Base, Employee


async def test_postgres_is_reachable(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        version = await connection.scalar(text("SHOW server_version_num"))

    assert int(version) >= 160000


def test_migrations_apply_revert_and_match_models(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)  # fails if models and migrations have drifted apart
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


MODEL_SCHEMA = "model_parity_check"  # scratch schema in the test database only


async def schema_definitions(engine: AsyncEngine, schema: str) -> dict[str, list[tuple]]:
    """Columns, constraints and indexes of the models' tables in one schema, with the
    schema name removed so that two schemas can be compared."""
    params = {"schema": schema, "tables": sorted(Base.metadata.tables)}
    queries = {
        "columns": "SELECT table_name, column_name, data_type, udt_name, is_nullable,"
        " coalesce(column_default, '') FROM information_schema.columns"
        " WHERE table_schema = :schema AND table_name = ANY(:tables) ORDER BY 1, 2",
        "constraints": "SELECT c.relname, k.conname, pg_get_constraintdef(k.oid)"
        " FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid"
        " WHERE c.relnamespace = CAST(:schema AS regnamespace)"
        " AND c.relname = ANY(:tables) ORDER BY 1, 2",
        "indexes": "SELECT tablename, indexname, indexdef FROM pg_indexes"
        " WHERE schemaname = :schema AND tablename = ANY(:tables) ORDER BY 1, 2",
    }
    found = {}
    async with engine.connect() as connection:
        for section, sql in queries.items():
            rows = (await connection.execute(text(sql), params)).all()
            found[section] = [
                tuple(str(value).replace(f"{schema}.", "") for value in row) for row in rows
            ]
    return found


async def test_models_and_migrations_define_the_same_constraints_and_indexes(
    engine: AsyncEngine,
) -> None:
    """alembic check does not compare CHECK or EXCLUDE constraints, so the models are
    built in a scratch schema and every definition is compared with the migrated one."""
    async with engine.begin() as connection:
        await connection.execute(text(f"DROP SCHEMA IF EXISTS {MODEL_SCHEMA} CASCADE"))
        await connection.execute(text(f"CREATE SCHEMA {MODEL_SCHEMA}"))
    try:
        async with engine.begin() as connection:
            await connection.run_sync(
                lambda sync: Base.metadata.create_all(
                    sync.execution_options(schema_translate_map={None: MODEL_SCHEMA})
                )
            )
        from_models = await schema_definitions(engine, MODEL_SCHEMA)
        from_migrations = await schema_definitions(engine, "public")
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {MODEL_SCHEMA} CASCADE"))

    assert from_models["constraints"]  # the comparison saw the tables
    for section in ("columns", "constraints", "indexes"):
        assert from_models[section] == from_migrations[section], section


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
