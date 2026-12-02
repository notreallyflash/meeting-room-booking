"""Behaviour when a hosted database drops idle connections (Neon scales to zero).

Simulated on the isolated test database: the server-side backend of a pooled
connection is terminated, exactly what happens to every open connection when
Neon suspends its compute. Only connections this test opened are terminated.
"""

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.db import CONNECT_TIMEOUT_SECONDS, create_engine_for
from tests.conftest import make_settings

NEON_LIKE = "postgresql+asyncpg://u:p@ep-x-123.eu-central-1.aws.neon.tech/neondb"


async def _backend_pid(engine) -> int:
    async with engine.connect() as connection:
        return await connection.scalar(text("SELECT pg_backend_pid()"))


async def _terminate(test_database_url: str, pid: int) -> None:
    killer = create_engine_for(test_database_url)
    try:
        async with killer.connect() as connection:
            assert await connection.scalar(text("SELECT pg_terminate_backend(:p)"), {"p": pid})
    finally:
        await killer.dispose()


async def test_the_first_query_after_the_database_dropped_connections_succeeds(
    test_database_url: str, migrated_database: None
) -> None:
    engine = create_engine_for(test_database_url)
    try:
        before = await _backend_pid(engine)  # back in the pool, idle
        await _terminate(test_database_url, before)  # "Neon suspended"

        # The next request: pre-ping finds the dead connection and replaces it.
        after = await _backend_pid(engine)
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT count(*) FROM employees")) >= 0
    finally:
        await engine.dispose()
    assert after != before


async def test_without_pre_ping_the_same_situation_would_fail(
    test_database_url: str, migrated_database: None
) -> None:
    """Shows why pool_pre_ping matters: this is the error users would otherwise see."""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(test_database_url, pool_pre_ping=False)
    try:
        pid = await _backend_pid(engine)
        await _terminate(test_database_url, pid)
        with pytest.raises(DBAPIError):
            await _backend_pid(engine)
    finally:
        await engine.dispose()


def test_engine_settings_bound_the_connection_wait() -> None:
    engine = create_engine_for(NEON_LIKE)
    _args, kwargs = engine.dialect.create_connect_args(engine.url)
    assert engine.pool._pre_ping  # type: ignore[attr-defined]
    assert CONNECT_TIMEOUT_SECONDS == 10


def test_ssl_verify_full_reaches_asyncpg_unchanged() -> None:
    url = make_url(NEON_LIKE + "?ssl=verify-full")
    _args, kwargs = create_engine_for(str(url)).dialect.create_connect_args(url)
    assert kwargs["ssl"] == "verify-full"  # certificate and host name verified
    assert make_settings(database_url=str(url)).database_url.endswith("?ssl=verify-full")


@pytest.mark.parametrize(
    "query",
    ["?sslmode=require&channel_binding=require", "?sslmode=require", "?SSLMODE=verify-full"],
)
def test_libpq_style_ssl_parameters_are_refused_with_the_fix(query: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(database_url=NEON_LIKE + query)
    message = str(error.value)
    assert "ssl=verify-full" in message
    assert "ep-x-123" not in message and "u:p@" not in message  # never echo the URL
