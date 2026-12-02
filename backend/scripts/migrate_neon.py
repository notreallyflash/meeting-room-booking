"""Create the application schema on Neon with Alembic: preflight, migrate, verify.

Run in your own PowerShell window (see the command in DEPLOYMENT.md, section 5):

    cd C:\\Users\\HP\\meeting-room-booking\\backend
    .venv\\Scripts\\python scripts\\migrate_neon.py

Credentials
* The Neon URL is read once, at a hidden prompt. It is never printed, logged,
  saved, put on a command line or in an environment variable. There is no other
  way to give the script a URL.
* Errors are printed without traceback, with the URL, user, password, host,
  endpoint id and database name (raw and decoded forms) replaced by [redacted].

Which database
* Only the typed URL is used: by this script's own engine and, through
  config.attributes["database_url"], by Alembic (the mechanism the test suite
  uses). alembic.ini has no URL.
* The app's settings, which read the local .env (and with it the demo and test
  database URLs), are blocked: app.config.get_settings is replaced by a function
  that raises before Alembic loads env.py. Nothing in this script calls Settings.
* PG* environment variables inherited from the shell (PGHOST, PGPORT, PGUSER,
  PGPASSWORD, PGDATABASE, PGSSLMODE, PGSERVICE, PGPASSFILE, ...) are removed from
  this process, so none can fill in or change part of the connection.
  PGSSLROOTCERT is then set, for this process only, to the certifi CA bundle.

Safety
* The URL must pass app.check_database_url (postgresql+asyncpg, direct Neon host,
  plain database name, only ?ssl=verify-full, and the driver receives it).
* TLS is proven on this machine's side of the live connection (check_client_tls):
  TLS 1.2+ negotiated, CERT_REQUIRED, check_hostname on, checked against the URL's
  host, a verified chain, and a trust store that is exactly the certifi bundle.
  The server's pg_stat_ssl is shown for information only: behind Neon's
  TLS-terminating proxy it reports false for an encrypted, verified client link.
* Preflight is read-only (READ ONLY transaction) and stops on anything not
  expected for an empty database: a server other than PostgreSQL 18.7, any
  schema but public, any table, view, sequence, index, function or type, any
  extension but plpgsql, or no CREATE right.
* The migration runs only after you type MIGRATE. Alembic runs all revisions in
  one transaction (transactional DDL), so a failure leaves nothing behind.
* Verification is read-only: alembic current must be the single head, the four
  tables must exist and be empty, and the whole public schema must match the
  reference fingerprint (migrate_neon_expected.json, made by migrating a
  throwaway PostgreSQL 18.7 database with the same revisions).

Exit status: 0 success, 1 not started (bad input, not confirmed), 2 stopped by a
check, 3 failed with an error, 130 interrupted.
"""

import asyncio
import getpass
import json
import os
import ssl
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import certifi  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

import app.config  # noqa: E402
from app.check_database_url import check_database_url  # noqa: E402

EXPECTED_FILE = Path(__file__).resolve().with_name("migrate_neon_expected.json")
APP_TABLES = ("employees", "auth_sessions", "bookings", "login_throttles")
# PostgreSQL 18.7 exactly (major 18, minor 7), as server_version_num reports it. The
# server_version text may carry a build suffix ("18.7 (3190d2f)" on Neon), so it is
# shown for information but never compared.
EXPECTED_SERVER_VERSION_NUM = 180007
EXPECTED_SERVER_VERSION = "18.7"
SYSTEM_SCHEMAS = "('pg_catalog', 'information_schema', 'pg_toast')"
CONNECT_TIMEOUT_SECONDS = 15


class Stop(Exception):
    """A preflight or verification finding: stop and report."""


def _settings_blocked() -> None:
    raise RuntimeError("blocked: this script never reads the app settings or .env")


def isolate_process_environment() -> None:
    """No .env through the app's settings, and no PG* variable from the shell."""
    app.config.get_settings = _settings_blocked  # env.py imports it after this
    for name in [n for n in os.environ if n.upper().startswith("PG")]:
        del os.environ[name]
    os.environ["PGSSLROOTCERT"] = certifi.where()


# --- Never show the URL or its parts ------------------------------------------------------


class Redactor:
    def __init__(self, url: str) -> None:
        parsed = make_url(url)
        raw = urlsplit(url)
        parts = [url, parsed.password, parsed.username, parsed.host, parsed.database]
        parts += [raw.username, raw.password, raw.hostname, raw.path.lstrip("/")]
        parts += [unquote(p) for p in parts if p]
        if parsed.host:
            parts.append(parsed.host.split(".", 1)[0])  # the endpoint id alone
        self.parts = sorted({p for p in parts if p and len(p) >= 3}, key=len, reverse=True)

    def __call__(self, message: object) -> str:
        message = str(message)
        for part in self.parts:
            message = message.replace(part, "[redacted]")
        return message


# --- Catalog queries (all read-only) ------------------------------------------------------

FINGERPRINT_QUERIES = {
    "relations": """
        SELECT c.relname || ':' || c.relkind::text FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' ORDER BY 1""",
    "columns": """
        SELECT table_name || '.' || column_name || ' ' || data_type || ' null=' || is_nullable
               || ' default=' || coalesce(column_default, '-')
        FROM information_schema.columns WHERE table_schema = 'public'
        ORDER BY table_name, ordinal_position""",
    "constraints": """
        SELECT conrelid::regclass::text || ' ' || conname || ' ' || contype::text || ' '
               || pg_get_constraintdef(oid)
        FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1""",
    "indexes": """
        SELECT indexname || ' ' || indexdef FROM pg_indexes
        WHERE schemaname = 'public' ORDER BY 1""",
    "triggers": """
        SELECT pg_get_triggerdef(oid) FROM pg_trigger
        WHERE NOT tgisinternal AND tgrelid IN (
            SELECT c.oid FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace)
        ORDER BY 1""",
    "functions": """
        SELECT proname || '(' || pg_get_function_identity_arguments(oid) || ')'
        FROM pg_proc WHERE pronamespace = 'public'::regnamespace ORDER BY 1""",
}

PREFLIGHT_QUERIES = {
    "server_version": "SHOW server_version",
    "server_version_num": "SHOW server_version_num",
    "version": "SELECT version()",
    "transaction_read_only": "SHOW transaction_read_only",
    "tls": """
        SELECT coalesce((SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()), false)::text""",
    "neon_settings": "SELECT count(*) FROM pg_settings WHERE name LIKE 'neon.%'",
    "schemas": f"""
        SELECT nspname FROM pg_namespace
        WHERE nspname NOT IN {SYSTEM_SCHEMAS} AND nspname NOT LIKE 'pg\\_%' ORDER BY 1""",
    "relations": f"""
        SELECT n.nspname || '.' || c.relname || ':' || c.relkind::text FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname NOT IN {SYSTEM_SCHEMAS} AND n.nspname NOT LIKE 'pg\\_%' ORDER BY 1""",
    "functions": f"""
        SELECT n.nspname || '.' || p.proname FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname NOT IN {SYSTEM_SCHEMAS} AND n.nspname NOT LIKE 'pg\\_%' ORDER BY 1""",
    "types": f"""
        SELECT n.nspname || '.' || t.typname FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname NOT IN {SYSTEM_SCHEMAS} AND n.nspname NOT LIKE 'pg\\_%'
          AND (t.typtype IN ('e', 'd', 'r', 'm')
               OR (t.typtype = 'c' AND NOT EXISTS (
                   SELECT FROM pg_class c WHERE c.reltype = t.oid AND c.relkind <> 'c')))
        ORDER BY 1""",
    "extensions": "SELECT extname FROM pg_extension ORDER BY 1",
    "can_create_in_public": "SELECT has_schema_privilege('public', 'CREATE')::text",
}


async def read_only(engine, queries: dict[str, str]) -> dict[str, list]:
    results: dict[str, list] = {}
    async with engine.connect() as connection:
        await connection.execute(text("SET TRANSACTION READ ONLY"))
        for name, sql in queries.items():
            results[name] = [row[0] for row in (await connection.execute(text(sql))).all()]
        await connection.rollback()
    return results


async def fingerprint(engine) -> dict[str, list]:
    return await read_only(engine, FINGERPRINT_QUERIES)


def check(ok: bool, label: str, problem: str = "") -> None:
    print(f"  {'PASS' if ok else 'STOP'}  {label}" + ("" if ok else f": {problem}"))
    if not ok:
        raise Stop(label)


def _ca_count(context: ssl.SSLContext) -> int:
    return context.cert_store_stats()["x509_ca"]


async def check_client_tls(engine, expected_host: str | None, require_certifi: bool) -> None:
    """Evidence from this client's own end of the connection, not from the server.

    Neon's proxy terminates TLS and talks to PostgreSQL itself, so the backend's
    pg_stat_ssl cannot say anything about the link from this machine. Instead the
    live asyncpg connection's socket is inspected: the ssl.SSLObject that completed
    the handshake, and the SSLContext it was made with. A handshake with
    CERT_REQUIRED and check_hostname=True only succeeds when the certificate chains
    to a CA in that context and is valid for server_hostname. Anything that cannot
    be inspected stops the script: it is never assumed.
    """
    print("  Client-side TLS evidence (this machine's end of the connection):")
    async with engine.connect() as connection:
        raw = await connection.get_raw_connection()
        transport = getattr(raw.driver_connection, "_transport", None)
        get_extra_info = getattr(transport, "get_extra_info", None)
        check(get_extra_info is not None, "the connection's socket can be inspected")
        ssl_object = get_extra_info("ssl_object")
        check(ssl_object is not None, "TLS was negotiated on this connection", "it is plaintext")
        version = ssl_object.version()
        check(version in ("TLSv1.2", "TLSv1.3"), f"TLS version {version}")
        print(f"  INFO  cipher: {ssl_object.cipher()[0]}")
        context = ssl_object.context
        check(
            context.verify_mode == ssl.CERT_REQUIRED,
            "the server certificate had to verify (CERT_REQUIRED)",
            f"verify_mode is {context.verify_mode!r}",
        )
        check(context.check_hostname, "host name verification was on (check_hostname)")
        check(
            (ssl_object.server_hostname or "").lower() == (expected_host or "").lower(),
            "it was checked against the host in the URL",
        )
        check(bool(ssl_object.getpeercert()), "the server presented a certificate that verified")
        chain = ssl_object.get_verified_chain()
        check(len(chain) >= 2, f"verified chain of {len(chain)} certificates up to a trusted CA")

        root = os.environ.get("PGSSLROOTCERT", "")
        if require_certifi:
            check(root == certifi.where(), "PGSSLROOTCERT is the certifi CA bundle")
        reference = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        reference.load_verify_locations(cafile=root)
        check(
            _ca_count(context) == _ca_count(reference) > 0,
            f"trust store is exactly the PGSSLROOTCERT bundle ({_ca_count(reference)} CAs)",
            f"the connection trusts {_ca_count(context)} CAs",
        )
        await connection.rollback()


def check_server_version(version_num: str | None, version_text: str | None) -> None:
    """Strict: exactly major 18, minor 7. Compared as server_version_num, never as text."""
    print(f"  INFO  server_version: {version_text} (server_version_num {version_num})")
    try:
        number = int(version_num or "")
    except ValueError:
        number = None
    found = f"{number // 10000}.{number % 10000}" if number is not None else repr(version_num)
    check(
        number == EXPECTED_SERVER_VERSION_NUM,
        f"PostgreSQL {EXPECTED_SERVER_VERSION} (server_version_num {EXPECTED_SERVER_VERSION_NUM})",
        f"the server is PostgreSQL {found}",
    )


async def preflight(engine, *, neon: bool, require_tls: bool, url_host: str | None) -> None:
    print("\n[2/4] Read-only preflight of the target database")
    if require_tls:
        await check_client_tls(engine, url_host, require_certifi=neon)
    found = await read_only(engine, PREFLIGHT_QUERIES)
    one = {key: (value[0] if value else None) for key, value in found.items()}
    print(f"  INFO  server: {one['version']}")
    # Informational only: behind a TLS-terminating proxy (Neon's) this is false
    # even though the client's connection is encrypted and verified.
    print(f"  INFO  server-side pg_stat_ssl.ssl (not used as evidence): {one['tls']}")
    check(one["transaction_read_only"] == "on", "preflight session is read-only")
    if neon:
        check_server_version(one["server_version_num"], one["server_version"])
        print(f"  INFO  Neon settings visible on the server: {one['neon_settings']}")
    check(found["schemas"] == ["public"], "only the public schema exists", str(found["schemas"]))
    check(not found["relations"], "no tables, views, sequences or indexes", str(found["relations"]))
    check(not found["functions"], "no functions", str(found["functions"]))
    check(not found["types"], "no types", str(found["types"]))
    extensions = found["extensions"]
    check(extensions == ["plpgsql"], "only the plpgsql extension", str(extensions))
    check(one["can_create_in_public"] == "true", "this role may create tables in public")
    print("  PASS  no application tables, no data and no alembic_version (nothing exists yet)")


async def verify(engine, cfg: Config, expected: dict[str, list]) -> None:
    print("\n[4/4] Read-only verification")
    print("  alembic current:")
    # env.py calls asyncio.run(), so Alembic commands run on a worker thread.
    await asyncio.to_thread(command.current, cfg, verbose=False)
    counts_sql = {t: f"SELECT count(*) FROM {t}" for t in APP_TABLES}
    counts_sql["alembic_version"] = "SELECT string_agg(version_num, ',') FROM alembic_version"
    counts = await read_only(engine, counts_sql)
    head = ScriptDirectory.from_config(cfg).get_current_head()
    check(counts["alembic_version"] == [head], f"alembic_version is {head} (head)")
    for table in APP_TABLES:
        check(counts[table] == [0], f"{table} exists and is empty (no data copied)")
    actual = await fingerprint(engine)
    for section, rows in expected.items():
        missing = sorted(set(rows) - set(actual.get(section, [])))
        extra = sorted(set(actual.get(section, [])) - set(rows))
        check(
            not missing and not extra,
            f"{section}: {len(rows)} as expected",
            f"missing {missing} extra {extra}",
        )
    print(
        "  INFO  includes ex_bookings_no_overlap (exclusion), "
        "trg_employees_revoke_sessions_on_activation_change (trigger)"
    )


async def run(url: str, *, neon: bool, require_tls: bool, confirm: bool, redact: Redactor) -> int:
    print("[1/4] Checking the URL (nothing is shown)")
    if neon:
        failures = [c for c in check_database_url(url) if not c.ok]
        for failure in failures:
            print(f"  STOP  {failure.rule}: {failure.fix}")
        if failures:
            return 1
        print("  PASS  all URL checks (postgresql+asyncpg, direct Neon host, ssl=verify-full)")
        print("  INFO  PGSSLROOTCERT for this process: the certifi CA bundle; other PG* removed")

    if not EXPECTED_FILE.is_file():
        print(f"  STOP  the reference fingerprint {EXPECTED_FILE.name} is missing")
        return 1
    expected = json.loads(EXPECTED_FILE.read_text(encoding="utf-8"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["database_url"] = url  # the only database Alembic can reach
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    if len(heads) != 1:
        print(f"  STOP  the migration graph has {len(heads)} heads: {heads}")
        return 2
    chain = [r.revision for r in reversed(list(script.walk_revisions()))]

    engine = create_async_engine(url, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS})
    try:
        await preflight(engine, neon=neon, require_tls=require_tls, url_host=make_url(url).host)
        print(f"\n[3/4] Migration: alembic upgrade head ({' -> '.join(chain)}, head {heads[0]})")
        if confirm:
            answer = await asyncio.to_thread(
                input, "  Type MIGRATE to create the schema on this database: "
            )
            if answer.strip() != "MIGRATE":
                print("  Not confirmed. Nothing was changed.")
                return 1
        await asyncio.to_thread(command.upgrade, cfg, "head")
        print("  upgrade head finished")
        await verify(engine, cfg, expected)
    except Stop as stop:
        print(f"\nSTOPPED at: {stop}. Report this output; do not retry blindly.")
        return 2
    finally:
        await engine.dispose()
    print("\nSUCCESS: schema created and verified. No data was copied.")
    return 0


def main() -> int:
    if len(sys.argv) > 1:
        print("This script takes no arguments: the URL is asked for at a hidden prompt.")
        return 1
    isolate_process_environment()
    url = getpass.getpass("Neon DATABASE_URL (input hidden): ").strip()
    if not url:
        print("No URL given. Nothing was done.")
        return 1
    try:
        redact = Redactor(url)
    except Exception:
        print("STOP  the input is not a valid URL. Nothing was done.")
        return 1
    try:
        return asyncio.run(run(url, neon=True, require_tls=True, confirm=True, redact=redact))
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except Exception as exc:  # never a traceback: it could quote connection details
        print(f"\nFAILED: {type(exc).__name__}: {redact(exc)}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
