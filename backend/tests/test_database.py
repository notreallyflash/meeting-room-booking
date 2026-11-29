"""Checks that PostgreSQL is reachable and that Alembic migrations run."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

BACKEND_DIR = Path(__file__).resolve().parents[1]


async def test_postgres_is_reachable(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        version = await connection.scalar(text("SHOW server_version_num"))

    assert int(version) >= 160000


def test_migrations_upgrade_to_head(test_database_url: str) -> None:
    config = Config(BACKEND_DIR / "alembic.ini")
    config.attributes["database_url"] = test_database_url
    config.attributes["configure_logging"] = False

    command.upgrade(config, "head")
    command.check(config)  # fails if models and migrations have drifted apart
