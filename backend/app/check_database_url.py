"""Check a Neon DATABASE_URL before it is pasted into Render, without revealing it.

Run in backend/:

    .venv\\Scripts\\python -m app.check_database_url          (hidden prompt)
    .venv\\Scripts\\python -m app.check_database_url --env    (reads $env:DATABASE_URL)

The URL is never taken from the command line (it would land in shell history),
and it is never printed, logged or saved. The output names each rule and whether
it passed; it never contains the URL or any part of it (user, password, host,
database name or query). Nothing connects to the database.

The expected form is

    postgresql+asyncpg://USER:PASSWORD@DIRECT_HOST/DATABASE?ssl=verify-full

PGSSLROOTCERT is a separate setting, never part of the URL: it names the CA bundle
asyncpg uses to verify the server's certificate. Its state in this shell is
reported for information (it matters when running Alembic from the laptop).

Exit status: 0 when every check passes, 1 otherwise.
"""

import argparse
import getpass
import os
import re
import sys
from dataclasses import dataclass

from sqlalchemy.engine import make_url

# A plain database name: what Neon creates (neondb) and what it allows without quoting.
# Anything else (&, ?, =, %, /, spaces) means the query was glued onto the name.
_PLAIN_NAME = re.compile(r"[A-Za-z0-9_-]{1,63}")
NEON_HOST_SUFFIX = ".neon.tech"
POSTGRES_PORT = 5432


@dataclass(frozen=True)
class Check:
    rule: str
    ok: bool
    fix: str = ""


def check_database_url(url: str) -> list[Check]:
    """Every rule, in order. Results carry fixed texts only, never part of `url`."""
    checks: list[Check] = []

    def add(rule: str, ok: bool, fix: str) -> None:
        checks.append(Check(rule, ok, "" if ok else fix))

    add(
        "one line, no spaces or quotes",
        url == url.strip() and not any(c.isspace() for c in url) and url[:1] not in "\"'<",
        "paste only the URL itself: no quotes, spaces, line breaks or KEY= prefix",
    )
    try:
        parsed = make_url(url.strip())
        _ = parsed.port  # raises for a malformed port
    except Exception:  # the parser's message may quote the URL: never shown
        add("parses as a URL", False, "the text is not a valid database URL")
        return checks
    add("parses as a URL", True, "")

    add(
        "scheme is postgresql+asyncpg",
        parsed.drivername == "postgresql+asyncpg",
        "start with postgresql+asyncpg:// (Neon shows postgresql://; postgres:// is wrong too)",
    )
    add("user name present", bool(parsed.username), "USER is missing before ':'")
    add("password present", bool(parsed.password), "PASSWORD is missing between ':' and '@'")

    host = (parsed.host or "").lower()
    add("host present", bool(host), "DIRECT_HOST is missing after '@'")
    add(
        "direct endpoint, not the pooler",
        bool(host) and "-pooler" not in host.split(".", 1)[0],
        "use Neon's direct host: turn 'Connection pooling' off in Neon's Connect dialog "
        "(the host must not contain -pooler)",
    )
    add(
        "host is a Neon endpoint (ep-....neon.tech)",
        host.startswith("ep-") and host.endswith(NEON_HOST_SUFFIX),
        "copy the host from Neon's Connect dialog; it looks like ep-name-123.REGION.aws.neon.tech",
    )
    add(
        "port is the default (5432)",
        parsed.port in (None, POSTGRES_PORT),
        "leave the port out, or use 5432",
    )
    add(
        "database name is a plain name",
        bool(parsed.database) and bool(_PLAIN_NAME.fullmatch(parsed.database or "")),
        "the URL must be .../DATABASE?ssl=verify-full: the query starts with '?', "
        "not '&', and must not be percent-encoded",
    )

    names = set(parsed.query)
    add(
        "query has ssl=verify-full",
        parsed.query.get("ssl") == "verify-full",
        "end the URL with ?ssl=verify-full (never require, prefer, allow or disable)",
    )
    add(
        "query has nothing else",
        names <= {"ssl"},
        "remove every other parameter (sslmode, channel_binding, sslrootcert, ...): "
        "the CA bundle is the separate PGSSLROOTCERT setting, not part of the URL",
    )

    # What SQLAlchemy actually hands to asyncpg.connect(): the end-to-end proof that
    # ssl=verify-full survives parsing.
    if parsed.drivername == "postgresql+asyncpg":
        from sqlalchemy.ext.asyncio import create_async_engine

        engine = create_async_engine(parsed)  # creates no connection
        _args, kwargs = engine.dialect.create_connect_args(parsed)
        add(
            "the driver receives ssl=verify-full",
            kwargs.get("ssl") == "verify-full",
            "asyncpg would not get ssl=verify-full; it would fall back to sslmode=prefer",
        )
    return checks


def local_root_cert_state() -> str:
    """PGSSLROOTCERT in this shell: unset, readable or not readable. Never the path."""
    root = os.environ.get("PGSSLROOTCERT")
    if not root:
        return "unset (only needed here to run Alembic from this machine; DEPLOYMENT.md, 5)"
    if os.path.isfile(root) and os.access(root, os.R_OK):
        return "set, file readable"
    return "set, but the file is NOT readable"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.check_database_url",
        description="Check a Neon DATABASE_URL without revealing it. Connects to nothing.",
    )
    parser.add_argument("--env", action="store_true", help="read DATABASE_URL from the environment")
    args = parser.parse_args(argv)

    if args.env:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            print("DATABASE_URL is not set in this shell.")
            return 1
    else:
        url = getpass.getpass("DATABASE_URL (input hidden): ")

    checks = check_database_url(url)
    del url
    for check in checks:
        line = f"{'PASS' if check.ok else 'FAIL'}  {check.rule}"
        print(line if check.ok else f"{line}\n      fix: {check.fix}")
    print(f"INFO  PGSSLROOTCERT in this shell: {local_root_cert_state()}")
    passed = all(check.ok for check in checks)
    print("All checks passed." if passed else "Do not use this URL yet.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
