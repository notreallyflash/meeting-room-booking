"""The guard that keeps the tests' TRUNCATE cleanup away from the real database (MRB-SEC-10)."""

import os
import socket
import subprocess
import sys

import pytest
from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
from sqlalchemy.engine import make_url

from tests.conftest import BACKEND_DIR, EXIT_UNSAFE
from tests.db_safety import UnsafeTestDatabase, check_test_database_url

APP = "postgresql+asyncpg://booking:app-password@127.0.0.1:5433/booking"
TEST = "postgresql+asyncpg://booking:app-password@127.0.0.1:5433/booking_test"


# --- The check itself (parses only, never connects) -------------------------------------------


def test_a_separate_test_database_is_accepted() -> None:
    check_test_database_url(TEST, APP)


@pytest.mark.parametrize(
    "test_url",
    [
        # Same database, whoever logs in.
        "postgresql+asyncpg://booking_test:other-secret@127.0.0.1:5433/booking_test",
        "postgresql+asyncpg://admin@127.0.0.1:5433/booking_test",
        # Same server spelt differently, or reached through another driver.
        "postgresql+asyncpg://u:p@localhost:5433/booking_test",
        "postgresql+asyncpg://u:p@[::1]:5433/booking_test",
        "postgresql+psycopg://u:p@127.0.0.1:5433/booking_test",
        "postgresql+asyncpg://u:p@127.0.0.1:5433/Booking_test",  # differs only in case
    ],
)
def test_the_same_database_under_another_login_or_spelling_is_refused(test_url: str) -> None:
    app_url = "postgresql+asyncpg://booking:app-password@127.0.0.1:5433/booking_test"

    with pytest.raises(UnsafeTestDatabase, match="same database as DATABASE_URL"):
        check_test_database_url(test_url, app_url)


@pytest.mark.parametrize(
    ("app_host", "test_host"),
    [
        ("127.0.0.1", "127.0.0.2"),  # all of 127.0.0.0/8 is this machine
        ("127.0.0.1", "127.255.255.254"),
        ("localhost", "localhost."),  # the fully qualified spelling
        ("LOCALHOST.", "127.0.0.1"),
        ("[::1]", "[0:0:0:0:0:0:0:1]"),  # expanded IPv6 loopback
        ("[::1]", "[0000:0000:0000:0000:0000:0000:0000:0001]"),
        ("127.0.0.1", "[::ffff:127.0.0.1]"),  # IPv4-mapped IPv6
        ("localhost", "[::ffff:127.0.0.2]"),
        ("[::1]", "127.0.0.5"),
    ],
)
def test_every_spelling_of_this_machine_is_the_same_host(app_host: str, test_host: str) -> None:
    app_url = f"postgresql+asyncpg://booking:a@{app_host}:5433/booking_test"
    test_url = f"postgresql+asyncpg://other:b@{test_host}:5433/booking_test"

    with pytest.raises(UnsafeTestDatabase, match="same database as DATABASE_URL"):
        check_test_database_url(test_url, app_url)


@pytest.mark.parametrize(
    ("app_host", "test_host"),
    [
        ("10.0.0.5", "[::ffff:10.0.0.5]"),  # one remote address, two spellings
        ("[2001:db8::1]", "[2001:0db8:0000:0000:0000:0000:0000:0001]"),
        ("db.internal", "DB.Internal."),
    ],
)
def test_other_addresses_and_names_match_in_any_spelling(app_host: str, test_host: str) -> None:
    with pytest.raises(UnsafeTestDatabase, match="same database"):
        check_test_database_url(
            f"postgresql+asyncpg://u:p@{test_host}:5432/rooms_test",
            f"postgresql+asyncpg://u:p@{app_host}:5432/rooms_test",
        )


@pytest.mark.parametrize(
    ("app_host", "test_host"),
    [("10.0.0.5", "10.0.0.6"), ("127.0.0.1", "10.0.0.5"), ("[::1]", "[::2]")],
)
def test_genuinely_different_hosts_are_still_accepted(app_host: str, test_host: str) -> None:
    check_test_database_url(
        f"postgresql+asyncpg://u:p@{test_host}:5432/rooms_test",
        f"postgresql+asyncpg://u:p@{app_host}:5432/rooms_test",
    )


PG = "postgresql+asyncpg://u:p@"


@pytest.mark.parametrize(
    ("test_url", "app_url"),
    [
        # No host at all: the driver uses PGHOST, else a local socket or localhost.
        (f"{PG}/booking_test", f"{PG}localhost/booking_test"),
        (f"{PG}/booking_test", f"{PG}127.0.0.1:5432/booking_test"),
        (f"{PG}/booking_test", f"{PG}[::1]/booking_test"),
        ("postgresql+asyncpg:///booking_test", f"{PG}localhost/booking_test"),
        (f"{PG}localhost/booking_test", f"{PG}/booking_test"),  # either side
        (f"{PG}/booking_test", f"{PG}db.internal/booking_test"),  # PGHOST could name it
        # A Unix-domain socket directory is this machine.
        (f"{PG}/booking_test?host=/var/run/postgresql", f"{PG}localhost/booking_test"),
        (f"{PG}/booking_test?host=/tmp", f"{PG}/booking_test?host=/var/run/postgresql"),
        (f"{PG}%2Fvar%2Frun%2Fpostgresql/booking_test", f"{PG}127.0.0.1/booking_test"),
        (f"{PG}/booking_test?host=/tmp&port=5433", f"{PG}localhost:5433/booking_test"),
        # A host given in the query instead of the address part.
        (f"{PG}/booking_test?host=127.0.0.1", f"{PG}localhost:5432/booking_test"),
        (f"{PG}/booking_test?host=localhost:5433", f"{PG}[::1]:5433/booking_test"),
        (f"{PG}/booking_test?host=10.0.0.5,10.0.0.6", f"{PG}10.0.0.6/booking_test"),
        (
            f"{PG}/booking_test?host=10.0.0.5:5433,10.0.0.6:5433",
            f"{PG}10.0.0.6:5433/booking_test",
        ),
    ],
)
def test_socket_and_hostless_urls_that_may_reach_the_same_database_are_refused(
    test_url: str, app_url: str
) -> None:
    with pytest.raises(UnsafeTestDatabase, match="same database as DATABASE_URL"):
        check_test_database_url(test_url, app_url)


@pytest.mark.parametrize(
    ("test_url", "app_url"),
    [
        # A local socket is not a remote server, and a remote host is never made local.
        (f"{PG}/booking_test?host=/var/run/postgresql", f"{PG}db.internal/booking_test"),
        (f"{PG}db.internal/booking_test", f"{PG}/booking_test?host=/tmp"),
        (f"{PG}/booking_test?host=10.0.0.5", f"{PG}localhost/booking_test"),
        # Same machine, but another server (port) or another database.
        (f"{PG}/booking_test?host=/tmp&port=5434", f"{PG}localhost:5433/booking_test"),
        (f"{PG}/booking_test", f"{PG}localhost/booking"),
    ],
)
def test_socket_and_hostless_urls_for_a_different_database_are_accepted(
    test_url: str, app_url: str
) -> None:
    check_test_database_url(test_url, app_url)


# --- A host in the query string replaces the address-part host ---------------------------------


@pytest.mark.parametrize(
    ("url", "host", "port"),
    [
        # The query host wins over the address part, and brings its own port.
        (f"{PG}different-host/booking_test?host=127.0.0.1:5433", "127.0.0.1", 5433),
        (f"{PG}different-host:6000/booking_test?host=127.0.0.1:5433", "127.0.0.1", 5433),
        # A query host without a port keeps the address part's port.
        (f"{PG}different-host:5433/booking_test?host=localhost", "localhost", 5433),
        # An empty ?host= is dropped by the URL parser.
        (f"{PG}different-host:5433/booking_test?host=", "different-host", 5433),
        # Repeated host= parameters are fallback hosts.
        (
            f"{PG}different-host/booking_test?host=10.9.9.9:6000&host=127.0.0.1:5433",
            ["10.9.9.9", "127.0.0.1"],
            [6000, 5433],
        ),
        # A comma-separated list with matching ports.
        (
            f"{PG}different-host/booking_test?host=10.9.9.9,localhost&port=6000,5433",
            ["10.9.9.9", "localhost"],
            [6000, 5433],
        ),
    ],
)
def test_the_premise_sqlalchemy_connects_to_the_query_host(
    url: str, host: object, port: object
) -> None:
    # SQLAlchemy's own asyncpg dialect, called directly: pure computation, no connection.
    _, options = PGDialect_asyncpg().create_connect_args(make_url(url))

    assert (options["host"], options["port"]) == (host, port)


@pytest.mark.parametrize(
    "test_url",
    [
        f"{PG}different-host/booking_test?host=127.0.0.1:5433",
        f"{PG}different-host:6000/booking_test?host=127.0.0.1:5433",
        f"{PG}different-host:5433/booking_test?host=localhost",  # keeps the address port
        f"{PG}different-host/booking_test?host=10.9.9.9:6000&host=127.0.0.1:5433",
        f"{PG}different-host/booking_test?host=127.0.0.1:5433&host=10.9.9.9:6000",
        f"{PG}different-host/booking_test?host=10.9.9.9,localhost&port=6000,5433",
        f"{PG}different-host/booking_test?host=/var/run/postgresql&port=5433",
    ],
)
def test_a_query_host_reaching_the_app_database_is_refused(test_url: str) -> None:
    app_url = f"{PG}127.0.0.1:5433/booking_test"

    with pytest.raises(UnsafeTestDatabase, match="same database as DATABASE_URL"):
        check_test_database_url(test_url, app_url)


@pytest.mark.parametrize(
    "test_url",
    [
        # The address part names the app's server, but the query sends it elsewhere.
        f"{PG}127.0.0.1:5433/booking_test?host=10.9.9.9:5433",
        f"{PG}localhost:5433/booking_test?host=db-test.internal",  # keeps port 5433
        f"{PG}127.0.0.1:5433/booking_test?host=10.9.9.9:5433&host=10.9.9.8:5433",
        f"{PG}127.0.0.1:5433/booking_test?host=10.9.9.9,10.9.9.8&port=5433,5433",
        # An empty ?host= is dropped when the URL is parsed: the address part applies.
        f"{PG}different-host/booking_test?host=",
        # This machine, but explicitly another server (port).
        f"{PG}127.0.0.1:5433/booking_test?host=localhost:5434",
    ],
)
def test_a_query_host_on_a_genuinely_different_server_is_accepted(test_url: str) -> None:
    check_test_database_url(test_url, f"{PG}127.0.0.1:5433/booking_test")


def test_the_app_url_query_host_is_honoured_too() -> None:
    app_url = f"{PG}remote.example/booking_test?host=127.0.0.1:5433"

    with pytest.raises(UnsafeTestDatabase, match="same database"):
        check_test_database_url(f"{PG}localhost:5433/booking_test", app_url)
    check_test_database_url(f"{PG}remote.example:5433/booking_test", app_url)


def test_the_check_never_looks_names_up(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the guard must not resolve names or open connections")

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "create_connection"):
        monkeypatch.setattr(socket, name, no_network)

    # A name that might resolve to this machine is compared as written, not resolved.
    check_test_database_url(
        "postgresql+asyncpg://u:p@db.internal:5433/booking_test",
        "postgresql+asyncpg://u:p@127.0.0.1:5433/booking_test",
    )
    with pytest.raises(UnsafeTestDatabase):
        check_test_database_url(TEST.replace("127.0.0.1", "localhost."), TEST)
    # Query-string hosts are read as text too, with nothing resolved.
    with pytest.raises(UnsafeTestDatabase):
        check_test_database_url(f"{PG}elsewhere.internal/booking_test?host=127.0.0.1:5433", TEST)
    check_test_database_url(f"{PG}127.0.0.1:5433/booking_test?host=db-test.internal", TEST)


def test_the_check_reads_no_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    urls = [
        (f"{PG}/booking_test", f"{PG}db.internal:5433/booking_test"),
        (f"{PG}x/booking_test?host=localhost", TEST),
        (f"{PG}127.0.0.1:5434/booking_test", TEST),
    ]

    def outcomes() -> list[bool]:
        results = []
        for test_url, app_url in urls:
            try:
                check_test_database_url(test_url, app_url)
                results.append(True)
            except UnsafeTestDatabase:
                results.append(False)
        return results

    for name in ("PGHOST", "PGPORT", "PGDATABASE"):
        monkeypatch.delenv(name, raising=False)
    without = outcomes()
    monkeypatch.setenv("PGHOST", "10.9.9.9")
    monkeypatch.setenv("PGPORT", "5434")
    monkeypatch.setenv("PGDATABASE", "other_test")

    assert outcomes() == without == [False, False, True]


def test_exactly_identical_urls_are_refused() -> None:
    same = "postgresql+asyncpg://u:p@db.internal:5432/rooms_test"

    with pytest.raises(UnsafeTestDatabase, match="same database"):
        check_test_database_url(same, same)


@pytest.mark.parametrize(
    ("test_url", "app_url"),
    [
        # No port: the driver may use PGPORT, so it could be any port.
        ("{pg}db.internal/rooms_test", "{pg}db.internal:5432/rooms_test"),
        ("{pg}db.internal/rooms_test", "{pg}db.internal:5433/rooms_test"),
        ("{pg}localhost:5433/rooms_test", "{pg}127.0.0.1/rooms_test"),  # either side
        ("{pg}[::1]/rooms_test", "{pg}localhost/rooms_test"),  # neither side
        ("{pg}/rooms_test?host=/tmp", "{pg}localhost:5433/rooms_test"),  # socket
    ],
)
def test_a_url_without_a_port_may_match_any_port(test_url: str, app_url: str) -> None:
    test_url, app_url = test_url.format(pg=PG), app_url.format(pg=PG)

    with pytest.raises(UnsafeTestDatabase, match="same database as DATABASE_URL"):
        check_test_database_url(test_url, app_url)


@pytest.mark.parametrize(
    ("test_port", "app_port"), [(5432, 5433), (5433, 5432), (5433, 5434), (1, 65535)]
)
def test_explicitly_different_ports_are_still_accepted(test_port: int, app_port: int) -> None:
    check_test_database_url(
        f"{PG}localhost:{test_port}/rooms_test", f"{PG}localhost:{app_port}/rooms_test"
    )
    check_test_database_url(
        f"{PG}/rooms_test?host=/tmp&port={test_port}", f"{PG}127.0.0.1:{app_port}/rooms_test"
    )


@pytest.mark.parametrize("name", ["booking", "booking_testing", "test_booking", "bookingtest", ""])
def test_a_database_name_without_the_test_suffix_is_refused(name: str) -> None:
    with pytest.raises(UnsafeTestDatabase, match="ending in '_test'"):
        check_test_database_url(f"postgresql+asyncpg://u:p@127.0.0.1:5433/{name}", APP)


@pytest.mark.parametrize(
    "test_url",
    [
        "postgresql+asyncpg://u:p@127.0.0.1:5434/booking_test",  # another server on this machine
        "postgresql+asyncpg://u:p@db-test.internal:5432/booking_test",  # another host
    ],
)
def test_a_test_database_on_another_server_is_accepted(test_url: str) -> None:
    check_test_database_url(test_url, "postgresql+asyncpg://u:p@127.0.0.1:5434/booking")


def test_errors_never_contain_the_urls_or_passwords() -> None:
    secret_url = "postgresql+asyncpg://u:Sup3r-Secret@127.0.0.1:5433/booking"

    for test_url in (secret_url, "not a url"):
        with pytest.raises(UnsafeTestDatabase) as refused:
            check_test_database_url(test_url, secret_url)
        assert "Sup3r-Secret" not in str(refused.value)
        assert "127.0.0.1" not in str(refused.value)


# --- The guard in a real test run -----------------------------------------------------------------
#
# These run pytest in a child process with both URLs pointing at a port nothing
# listens on (127.0.0.1:1), so even a broken guard could not reach any database.


def run_database_test(database_url: str, test_database_url: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "DATABASE_URL": database_url,  # environment variables take precedence over .env
        "TEST_DATABASE_URL": test_database_url,
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/test_health.py::test_health_reports_api_and_database",
        ],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


UNREACHABLE = "postgresql+asyncpg://u:p@127.0.0.1:1/booking"
UNREACHABLE_TEST = "postgresql+asyncpg://u:p@127.0.0.1:1/booking_test"


@pytest.mark.parametrize(
    ("app_url", "test_database_url", "reason"),
    [
        (UNREACHABLE_TEST, UNREACHABLE_TEST, "same database as DATABASE_URL"),
        (
            "postgresql+asyncpg://other:creds@localhost:1/booking_test",
            UNREACHABLE_TEST,
            "same database as DATABASE_URL",
        ),
        (UNREACHABLE, "postgresql+asyncpg://u:p@127.0.0.1:1/booking_copy", "ending in '_test'"),
    ],
    ids=["identical", "other-credentials", "no-test-suffix"],
)
def test_an_unsafe_url_stops_the_run_before_any_connection_or_cleanup(
    app_url: str, test_database_url: str, reason: str
) -> None:
    result = run_database_test(app_url, test_database_url)
    output = result.stdout + result.stderr

    assert result.returncode == EXIT_UNSAFE, output
    assert "Refusing to run the database tests" in output
    assert reason in output
    # Stopped before migrations or the engine tried to connect (which would fail here).
    assert "Connect call failed" not in output
    assert "ConnectionRefusedError" not in output
    assert "1 passed" not in output


def test_a_safe_url_gets_past_the_guard() -> None:
    # The control case: with a valid, separate test database the guard lets the run
    # continue, and it then fails only because nothing listens on port 1.
    result = run_database_test(UNREACHABLE, "postgresql+asyncpg://u:p@127.0.0.1:1/other_test")
    output = result.stdout + result.stderr

    assert "Refusing to run the database tests" not in output
    assert result.returncode not in (0, EXIT_UNSAFE), output
