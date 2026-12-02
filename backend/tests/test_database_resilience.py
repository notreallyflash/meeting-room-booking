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


@pytest.mark.parametrize(
    "scheme",
    ["postgresql", "postgres", "postgresql+psycopg", "postgresql+psycopg2", "POSTGRESQL"],
)
@pytest.mark.parametrize("field", ["database_url", "test_database_url"])
def test_a_url_without_the_asyncpg_driver_is_refused_at_start_up(scheme: str, field: str) -> None:
    # Otherwise the API starts, passes the liveness check, and answers every request
    # that needs the database with 500 (seen on the first Render deploy).
    url = f"{scheme}://u:p@ep-x-123.eu-central-1.aws.neon.tech/neondb?ssl=verify-full"
    with pytest.raises(ValidationError) as error:
        make_settings(**{field: url})
    message = str(error.value)
    assert "postgresql+asyncpg://" in message
    assert "ep-x-123" not in message and "u:p@" not in message  # never echo the URL


def _asyncpg_sslmode(url: str) -> str:
    """The SSL mode asyncpg itself derives from what SQLAlchemy hands it for this URL."""
    from asyncpg import connect_utils

    _args, kwargs = create_engine_for(url).dialect.create_connect_args(make_url(url))
    _addresses, params = connect_utils._parse_connect_dsn_and_args(
        dsn=None,
        host=kwargs["host"],
        port=kwargs.get("port"),
        user=kwargs["user"],
        password=kwargs["password"],
        passfile=None,
        database=kwargs["database"],
        ssl=kwargs.get("ssl"),
        direct_tls=None,
        server_settings=None,
        target_session_attrs=None,
        krbsrvname=None,
        gsslib=None,
        service=None,
        servicefile=None,
    )
    return params.sslmode.name


def test_verify_full_gives_asyncpg_verified_tls_without_a_plaintext_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import certifi

    monkeypatch.setenv("PGSSLROOTCERT", certifi.where())
    monkeypatch.delenv("PGSSLMODE", raising=False)
    # verify_full: TLS required, certificate and host name checked; asyncpg makes no
    # second, plaintext attempt in this mode.
    assert _asyncpg_sslmode(NEON_LIKE + "?ssl=verify-full") == "verify_full"


@pytest.mark.parametrize(
    "url",
    [
        NEON_LIKE,  # query missing
        NEON_LIKE + "&ssl=verify-full",  # & instead of ?: becomes part of the database name
        NEON_LIKE + "%3Fssl%3Dverify-full",  # percent-encoded ?: likewise
        NEON_LIKE + "?ssl=prefer",
        NEON_LIKE + "?ssl=allow",
        NEON_LIKE + "?ssl=disable",
        NEON_LIKE + "?ssl=require",  # encrypts without verifying anything
        NEON_LIKE + "?ssl=verify-ca",  # no host name check
        NEON_LIKE + "?ssl=VERIFY-FULL",
    ],
)
def test_a_remote_database_without_ssl_verify_full_is_refused_at_start_up(url: str) -> None:
    # The live failure: with no ssl parameter asyncpg uses "prefer", retries without TLS
    # after any early error, and Neon answers "connection is insecure".
    with pytest.raises(ValidationError) as error:
        make_settings(database_url=url)
    message = str(error.value)
    assert "ssl=verify-full" in message
    assert "ep-x-123" not in message and "u:p@" not in message  # never echo the URL


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://u:p@127.0.0.1:5433/booking",
        "postgresql+asyncpg://u:p@localhost:5433/booking",
        "postgresql+asyncpg://u:p@[::1]:5433/booking",
    ],
)
def test_a_database_on_this_machine_may_go_without_tls(url: str) -> None:
    assert make_settings(database_url=url).database_url == url


def test_the_tls_summary_shows_the_mode_but_never_the_connection_details(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from app.db import database_tls_summary

    bundle = tmp_path / "ca.pem"
    bundle.write_text("not checked here")
    monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
    monkeypatch.delenv("PGSSLMODE", raising=False)
    url = NEON_LIKE.replace("u:p", "neon_user:s3cret") + "?ssl=verify-full"
    summary = database_tls_summary(url)
    assert summary == (
        "Database TLS: driver=postgresql+asyncpg ssl=verify-full "
        "PGSSLROOTCERT=readable PGSSLMODE=unset"
    )
    for secret in ("ep-x-123", "neon.tech", "neon_user", "s3cret", "neondb", str(tmp_path)):
        assert secret not in summary

    monkeypatch.setenv("PGSSLROOTCERT", str(tmp_path / "missing.pem"))
    monkeypatch.setenv("PGSSLMODE", "prefer")
    summary = database_tls_summary(NEON_LIKE + "?ssl=s3cret-ish")
    assert "ssl=other" in summary and "s3cret" not in summary
    assert "PGSSLROOTCERT=NOT READABLE" in summary and "PGSSLMODE=set" in summary
    assert "ssl=absent" in database_tls_summary(NEON_LIKE)


@pytest.mark.parametrize(
    "url",
    [
        "POSTGRESQL+ASYNCPG://u:p@ep-x-123.eu-central-1.aws.neon.tech/neondb",  # case matters
        "postgresql+asyncpg://u:p@ep-x-123.eu-central-1.aws.neon.tech:54x2/neondb",  # bad port
        "ep-x-123.eu-central-1.aws.neon.tech/neondb u:p@",  # not a URL at all
    ],
)
def test_a_url_the_engine_could_not_use_is_refused_at_start_up(url: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(database_url=url)
    message = str(error.value)
    assert "postgresql+asyncpg://" in message
    assert "ep-x-123" not in message and "u:p@" not in message and "54x2" not in message
