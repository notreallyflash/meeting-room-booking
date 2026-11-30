"""Refuses to run the database tests against anything but a separate test database.

The test fixtures empty their tables after every test (TRUNCATE ... CASCADE), so a
TEST_DATABASE_URL pointing at the real database would delete every employee,
session and booking in it. This check only parses the two URLs; it never connects.
"""

from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address
from urllib.parse import unquote

from sqlalchemy.engine import URL, make_url

TEST_DATABASE_SUFFIX = "_test"
LOOPBACK = "loopback"


class UnsafeTestDatabase(ValueError):
    """TEST_DATABASE_URL could be the application's own database."""


def _host_identity(host: str) -> str:
    """One spelling per host, worked out from the text alone (no DNS, no connection).

    - localhost, with or without its trailing dot (localhost.), and every loopback
      address are this machine: all of 127.0.0.0/8, ::1 in any spelling
      (0:0:0:0:0:0:0:1), and IPv4-mapped loopback such as ::ffff:127.0.0.1.
    - Any other IP address is written in its standard form, so different spellings
      of one address match (and an IPv4-mapped address matches its IPv4 form).
    - Any other name is lowercased, without a trailing dot.
    """
    host = host.strip("[]").lower()
    if host.endswith("."):
        host = host[:-1]
    if host == "localhost":
        return LOOPBACK
    try:
        address = ip_address(host)
    except ValueError:
        return host  # a name: compared as written, never resolved
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return LOOPBACK if address.is_loopback else address.compressed


Endpoint = tuple[str | None, int | None]  # (host spelling, port); None: may be any


def _port(text: str | None) -> int | None:
    return int(text) if text and text.isdigit() else None


def _split_host_port(token: str) -> tuple[str, str]:
    """'host:port', '[IPv6]:port', a bare name, IPv6 address or socket directory."""
    if token.startswith("["):
        host, _, rest = token[1:].partition("]")
        return host, rest[1:] if rest.startswith(":") else ""
    if token.count(":") == 1 and not token.startswith("/"):
        host, port = token.split(":")
        return host, port
    return token, ""


def _host_spelling(host: str) -> str | None:
    if not host:
        return None  # empty: the driver falls back to PGHOST, a local socket or localhost
    if host.startswith("/"):
        return LOOPBACK  # a Unix-domain socket directory is always this machine
    return _host_identity(host)


def _endpoints(url: URL) -> frozenset[Endpoint]:
    """The (host, port) pairs a URL can connect to, as SQLAlchemy's asyncpg dialect
    builds them (PGDialect_asyncpg.create_connect_args), worked out from the text alone.

    - A host in the query (?host=...) replaces the one in the address part
      (user@host:port/db): the dialect applies the query after the address part.
    - The query may give one host, a comma-separated list, or repeated host=
      parameters (fallback hosts), each optionally as host:port, with ports in
      ?port=... otherwise. A query host without any port keeps the address part's
      port, as the dialect does.
    - Without any host, the driver uses PGHOST, or a local socket or localhost: the
      host is left open (None) rather than assumed to be local.
    - A missing or unreadable port is left open (None): the driver may take it from
      PGPORT rather than use 5432.
    """
    if "host" not in url.query:
        host = unquote(url.host) if url.host else ""
        return frozenset({(_host_spelling(host), url.port)})

    value = url.query["host"]
    tokens = list(value) if isinstance(value, (list, tuple)) else value.split(",")
    pairs = [_split_host_port(token.strip()) for token in tokens]
    token_ports = [port for _, port in pairs]
    query_port = url.query.get("port")
    query_ports = list(query_port) if isinstance(query_port, (list, tuple)) else []
    if isinstance(query_port, str):
        query_ports = query_port.split(",")

    if any(token_ports):
        ports = token_ports
    elif query_ports:
        ports = query_ports
    elif len(pairs) == 1 and url.port is not None:
        ports = [str(url.port)]
    else:
        ports = [""] * len(pairs)
    if len(ports) != len(pairs):  # hosts and ports do not line up: any port for each
        ports = [""] * len(pairs)
    return frozenset(
        (_host_spelling(host), _port(port)) for (host, _), port in zip(pairs, ports, strict=True)
    )


def _may_be_same_endpoint(a: Endpoint, b: Endpoint) -> bool:
    hosts_match = a[0] is None or b[0] is None or a[0] == b[0]
    ports_match = a[1] is None or b[1] is None or a[1] == b[1]
    return hosts_match and ports_match


@dataclass(frozen=True)
class _Target:
    """Which database a URL reaches, as far as the URL alone can tell.

    The backend (postgresql), not the full driver name, is compared: asyncpg and
    psycopg URLs for the same server and database reach the same data. Hosts are
    compared as _host_identity() spells them (every spelling of this machine is one
    host), and a socket directory counts as this machine.
    """

    backend: str
    endpoints: frozenset[Endpoint]
    database: str

    def may_be(self, other: "_Target") -> bool:
        """True unless the two URLs certainly reach different databases."""
        return (
            self.backend == other.backend
            and self.database == other.database
            and any(
                _may_be_same_endpoint(mine, theirs)
                for mine in self.endpoints
                for theirs in other.endpoints
            )
        )


def _target(url: URL) -> _Target:
    return _Target(
        backend=url.get_backend_name(),
        endpoints=_endpoints(url),
        database=(url.database or "").casefold(),
    )


def check_test_database_url(test_url: str, app_url: str) -> None:
    """Raise UnsafeTestDatabase unless test_url is clearly a separate test database.

    Error messages name the rule, never the URLs, which hold passwords.
    """
    try:
        test, app = make_url(test_url), make_url(app_url)
    except Exception as exc:  # any parse failure: refuse rather than guess
        raise UnsafeTestDatabase("TEST_DATABASE_URL or DATABASE_URL is not a valid URL") from exc

    if not (test.database or "").endswith(TEST_DATABASE_SUFFIX):
        raise UnsafeTestDatabase(
            f"TEST_DATABASE_URL must name a database ending in '{TEST_DATABASE_SUFFIX}' "
            f"(for example booking{TEST_DATABASE_SUFFIX}). The tests empty every table in it."
        )
    if _target(test).may_be(_target(app)):
        raise UnsafeTestDatabase(
            "TEST_DATABASE_URL points, or may point, at the same database as DATABASE_URL "
            "(same server, port and database name, whatever the user name or password; a "
            "URL without a host may reach any server). The tests empty every table in it; "
            "use a separate test database."
        )
