# Atrium development guide

This guide takes a new developer from a fresh clone to a working local environment, and
describes the day-to-day workflow: migrations, tests, checks, scripts and the rules that
keep local work away from production.

Every command here comes from the repository's own files (`README.md`,
`backend/pyproject.toml`, `frontend/package.json`, `docker-compose.yml`, the script
docstrings and `.github/workflows/ci.yml`). The [README](../README.md#getting-started)
has the short version of the setup; this document adds the detail around it.

Related documents:

- [ARCHITECTURE.md](ARCHITECTURE.md): how the parts work together.
- [DATA_MODEL.md](DATA_MODEL.md): the schema and the migration history.
- [API_REFERENCE.md](API_REFERENCE.md): every endpoint.
- [REFERENCE.md](REFERENCE.md): every setting, and sign-in, registration and Google
  Calendar in detail.
- [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md): diagnosing a running service.
- [DEPLOYMENT.md](../DEPLOYMENT.md): production procedures. They are owner-run and are
  not part of local development.

## Contents

- [Required tools](#required-tools)
- [Repository layout](#repository-layout)
- [First-time setup](#first-time-setup)
- [Environment configuration](#environment-configuration)
- [Database and migrations](#database-and-migrations)
- [Running the application](#running-the-application)
- [Tests](#tests)
- [Linting, type checking and builds](#linting-type-checking-and-builds)
- [Continuous integration](#continuous-integration)
- [Scripts](#scripts)
- [Troubleshooting local setup](#troubleshooting-local-setup)
- [Safe development practices](#safe-development-practices)

## Required tools

| Tool | Version | Where the version comes from |
|---|---|---|
| Python | 3.13; 3.12 or newer is accepted | `requires-python = ">=3.12"` in `backend/pyproject.toml`; CI and the `Dockerfile` use 3.13 |
| Node.js | 22 | CI and the `Dockerfile` use 22. `frontend/package.json` declares no `engines` range, so other versions are untested |
| Docker with Compose | Any version that supports `docker compose up --wait` | For the local PostgreSQL container |
| PostgreSQL | 16 locally (`postgres:16-alpine`) | `docker-compose.yml`. CI also runs the suite on 18.7 |
| Git | Any recent version | |

Exact dependency versions are pinned: backend packages in `backend/constraints.txt`,
frontend packages in `frontend/package-lock.json`.

The commands in this guide are written for PowerShell on Windows, as in the README. On
macOS or Linux, use `.venv/bin/python` where a command says
`.\.venv\Scripts\python.exe`, and the matching `.venv/bin/alembic` and `.venv/bin/ruff`.

## Repository layout

```
backend/
  app/                FastAPI application
    api/              HTTP routes: health, auth, registration, rooms, availability, bookings, admin
    auth/             Passwords, sessions, route dependencies, throttling, registration tokens
    bookings/         Time rules, schedule calculations, the booking service
    admin.py          Administrator operations and their audit rows
    calendar_sync.py  Sync state, leases, retries and the background worker
    google_calendar.py  Calls to Google
    mail.py           Registration email through Brevo or SMTP
    config.py         Every setting and its validation
    models.py         SQLAlchemy models
    main.py           Application assembly and start-up checks
    seed.py           Creates test employees (python -m app.seed)
  alembic/            Migration environment and versions 0001 to 0012
  scripts/            Operator tools, run by hand
  tests/              Backend test suite (pytest, needs PostgreSQL)
  constraints.txt     Pinned backend versions
  pyproject.toml      Dependencies, pytest and Ruff configuration
frontend/
  src/pages/          Sign-in, sign-up, Room Schedule, My Bookings, Admin
  src/components/     Schedule grid, dialogs, layout
  src/api/            The API client and typed calls
  src/lib/            Pure helpers (time, schedule), with their tests
  src/test/           Frontend tests and the in-memory fake API
  package.json        Scripts and dependencies
  vite.config.ts      Dev server and the /api proxy
docker/postgres/      Init script that creates the test database
docs/                 Documentation
.github/workflows/    CI
.env.example          Template for local configuration
docker-compose.yml    Local PostgreSQL
Dockerfile, render.yaml   Hosted deployment (see DEPLOYMENT.md)
```

## First-time setup

Start in a terminal at the repository root.

**1. Configuration.** Copy the template, then set the one value it cannot ship with:

```powershell
Copy-Item .env.example .env
py -3.13 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Add the printed value to `.env` as `LOGIN_THROTTLE_HASH_SECRET=<generated value>`. The
API refuses to start without it.

**2. Database.** Start PostgreSQL and wait until it is healthy:

```powershell
docker compose up -d --wait
```

This listens on `127.0.0.1:5433` and creates two databases: `booking` for development
and `booking_test` for the automated tests.

**3. Backend.** Create a virtual environment, install the pinned dependencies, and build
the schema:

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" -c constraints.txt
.\.venv\Scripts\alembic.exe upgrade head
```

**4. Test employees.** Self-registration is off by default, so create accounts with the
seed script. It asks for one password (at least 12 characters, typed twice, hidden),
shared by `employee1@example.com`, `employee2@example.com` and `employee3@example.com`:

```powershell
.\.venv\Scripts\python.exe -m app.seed
```

**5. Frontend.** In a second terminal at the repository root:

```powershell
cd frontend
npm ci
```

Then continue with [Running the application](#running-the-application).

## Environment configuration

All configuration is environment variables. Locally they come from the `.env` file at
the repository root, which the backend reads whatever directory it is started from, and
which Docker Compose reads for the database container. Git ignores `.env` and every
`.env.*` file except `.env.example`.

`.env.example` documents every variable. [REFERENCE.md, "Configuration"](REFERENCE.md#configuration)
explains them. The ones a developer meets first:

| Variable | Local value | Notes |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | As in the template (`booking`, port `5433`) | Read by Docker Compose only |
| `DATABASE_URL` | `postgresql+asyncpg://<user>:<password>@127.0.0.1:5433/booking` | Must use the `postgresql+asyncpg` driver. Must agree with the `POSTGRES_*` values |
| `TEST_DATABASE_URL` | `postgresql+asyncpg://<user>:<password>@127.0.0.1:5433/booking_test` | The database name must end in `_test` |
| `LOGIN_THROTTLE_HASH_SECRET` | `<generated value>` | Required. Generate it as shown above |
| `CORS_ORIGINS` | `http://localhost:5173` | Exact origins. Also used by the cross-site request check |
| `SESSION_COOKIE_SECURE` | `false` | Accepted only while every origin is plain `http` on this machine |
| `ROOM_NAME`, `OFFICE_TIMEZONE`, `SLOT_MINUTES` | `Classroom`, `Asia/Kuwait`, `30` | Required. The frontend's time zone is fixed in `frontend/src/lib/time.ts` and must match `OFFICE_TIMEZONE` |
| `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `MAX_BOOKING_MINUTES`, `MAX_ADVANCE_DAYS` | Unset | Optional booking policies; not enforced while unset |
| `REGISTRATION_ENABLED` and the mail settings | Unset | See [Registration](REFERENCE.md#registration-optional-off-by-default) before enabling |
| `GOOGLE_CALENDAR_ID`, `GOOGLE_OAUTH_CLIENT_FILE`, `GOOGLE_OAUTH_REFRESH_TOKEN` | Unset | See [Google Calendar](REFERENCE.md#google-calendar). With all three set, the local API changes a real calendar |

Rules for `.env`:

- Never commit it, paste it into a ticket or chat, or copy values out of it into
  documentation. Use variable names and placeholders such as `<password>`.
- Once it is set up, leave it alone. Roadmap rule 11: do not read or modify `.env`
  files during development work, and never print a credential, token or database URL.
  Never copy a `.env` between checkouts (rule 18).
- The database password in `.env.example` is for the local container only. It must never
  be used anywhere else.
- Never put a production value in a local `.env`: not the production `DATABASE_URL`, not
  the production Google token, not the Brevo key.
- The settings refuse unsafe combinations at start-up, with a message that names the
  variable and never echoes its value. Read the message; do not work around it.

Two variables are read by the frontend dev server, from the shell and not from `.env`:
`ATRIUM_DEV_PORT` (default `5173`) and `ATRIUM_API_PROXY` (default
`http://127.0.0.1:8000`). They exist so that a second checkout can run beside the first.

## Database and migrations

The local database lives in a Docker volume, so it survives `docker compose down`. The
init script that creates `booking_test` runs only once, when the volume is first created.

Schema changes are Alembic migrations in `backend/alembic/versions/`. Alembic takes the
database from `DATABASE_URL` in `.env`. Run these from `backend`:

```powershell
.\.venv\Scripts\alembic.exe upgrade head      # apply all migrations
.\.venv\Scripts\alembic.exe current           # show the applied revision
.\.venv\Scripts\alembic.exe downgrade -1      # undo the latest migration
```

To change the schema:

1. Change `backend/app/models.py`.
2. Generate a migration:

   ```powershell
   .\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
   ```

3. Read and edit the generated file. Autogenerate does not see everything this schema
   uses: triggers, functions, extensions, the exclusion constraint and seeded rows are
   written by hand in the existing migrations. See
   [DATA_MODEL.md](DATA_MODEL.md#database-objects-that-the-models-do-not-show).
4. Follow the conventions of the existing migrations: do not import application code
   (repeat constants as literals, with a test that they match), and make a downgrade
   refuse when it would lose data.
5. Add tests. Every existing migration has upgrade and downgrade tests in
   `backend/tests/`.
6. Apply it locally with `upgrade head` and run the whole backend suite.

Points to know:

- **The backend tests do not need you to migrate `booking_test`.** The test fixtures
  migrate it themselves.
- **Downgrades can refuse.** Several refuse once the database holds data they would
  lose, for example any administrator or audit row for `0012`. The list is in
  [DATA_MODEL.md](DATA_MODEL.md#downgrade-restrictions). A refusal is not something to
  work around: see [Troubleshooting](#troubleshooting-local-setup).
- **A migration is never applied to production from a development workflow.** Production
  migrations are a separate, owner-run, reviewed procedure
  ([DEPLOYMENT.md, section 5](../DEPLOYMENT.md)). The helper used for `0012` is held
  outside the repository by the owner and migrates from `0004` only, so no reviewed
  procedure exists yet for applying a later revision to production. Remember that any
  new migration will eventually be applied there (rule 7).

## Running the application

Use two terminals, both starting at the repository root.

**Backend**, on `http://127.0.0.1:8000`, with interactive API documentation at `/docs`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-proxy-headers
```

**Frontend**, on `http://localhost:5173`:

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173` and sign in as a seeded employee. The Vite server forwards
`/api` to the backend, so the browser sees one origin.

Useful to know:

- Use `localhost:5173`, exactly as listed in `CORS_ORIGINS`. Opening the app as
  `127.0.0.1:5173` makes every sign-in and booking fail with `403`, because the origin
  no longer matches.
- **An Office Administrator** is made with `scripts/admin_role.py` (see
  [Scripts](#scripts)). There is no other way: no setting or API call grants the role.
- **Rooms.** A migrated database has one room, Classroom. Create others in the Admin tab
  once you have an administrator.
- **More employees.**
  `.\.venv\Scripts\python.exe -m app.seed --email "name@example.com" --name "Full Name"`
  adds one, and `--reset-password` sets the password again for existing accounts and
  signs them out.
- **Google Calendar sync and registration are off** unless configured. Read the
  REFERENCE sections linked above first. Get explicit approval before running a local
  API with Google settings: every booking and cancellation changes a real calendar.

## Tests

**Backend.** Needs the database container. From `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

- The suite uses `booking_test` only and empties its tables after every test.
- It refuses to start (`Refusing to run the database tests: ...`) unless
  `TEST_DATABASE_URL` names a database ending in `_test` that cannot be the same
  database as `DATABASE_URL`. The rule is explained in
  [REFERENCE.md, "Tests and checks"](REFERENCE.md#tests-and-checks).
- If `TEST_DATABASE_URL` is not set, the database tests are skipped, not failed. A local
  run with skips is not a passing run: CI treats any skip as a failure.
- `.env.example` carries `TEST_DATABASE_URL`, so a fresh clone has it in `.env`.
  Roadmap rule 8 is stricter for a machine that also holds working data: set it in the
  process environment only, and verify the host, port, database and user before a run.
- The tests never reach Google or a mail provider. The test settings switch Google
  Calendar off, and those tests run against fakes.
- Standard pytest selection works, for example
  `.\.venv\Scripts\python.exe -m pytest tests/test_bookings_api.py`.

**Frontend.** From `frontend`:

```powershell
npm test              # the whole suite once (vitest run)
npm run test:watch    # re-run on change (vitest)
```

The frontend tests run in jsdom against an in-memory fake of the API
(`frontend/src/test/fakeApi.ts`). They never call a server, so they do not prove
anything about the real backend. When an API contract changes, change the backend, its
tests, the fake and the frontend types together.

There is no end-to-end test that drives a browser against a real backend.

## Linting, type checking and builds

| Check | Command | Run from |
|---|---|---|
| Backend lint (Ruff) | `.\.venv\Scripts\ruff.exe check .` | `backend` |
| Frontend lint (ESLint) | `npm run lint` | `frontend` |
| Frontend type check | `npx tsc -b --noEmit` | `frontend` |
| Frontend production build | `npm run build` (runs `tsc -b`, then `vite build`) | `frontend` |
| Preview a production build | `npm run preview` | `frontend` |

- Ruff is configured in `backend/pyproject.toml`: line length 100 and the rule sets `E`,
  `F`, `I`, `UP` and `B`.
- No automatic formatter is configured for either side, and the backend has no static
  type checker configured.
- The production container image is defined by the `Dockerfile`. Building it is not part
  of the local workflow or of CI, and this guide gives no command for it.

## Continuous integration

`.github/workflows/ci.yml` runs on pull requests to, and pushes on,
`deploy/render-neon-brevo`, and can be started by hand. It uses no secrets, deploys
nothing and cannot reach any hosted service.

| Job | What it does | What a green result means |
|---|---|---|
| `backend`, once on PostgreSQL 16 and once on 18.7 | Installs the pinned dependencies on Python 3.13. Checks that the test database is the runner's own `booking_test`. Confirms the server version. Runs the whole pytest suite | Every backend test passed on both versions |
| The same job's last step | Reads the test report and fails if any test module did not run, if any test failed or was skipped, or if the tests of the documented administrator SQL in DEPLOYMENT.md, section 12 did not all run | Nothing was silently left out |
| `frontend`, on Node.js 22 | `npm ci`, `npx tsc -b --noEmit`, `npm run lint`, `npm test`, `npm run build` | Types, lint, tests and the production build all pass |

What CI does not check:

- **Ruff is not run in CI.** Run it locally before opening a pull request.
- The container image is not built.
- Nothing runs against Google, Brevo, Render or Neon.

Run the local equivalents of both jobs before pushing. The tests of the administrator
SQL read `DEPLOYMENT.md` itself: editing the five SQL blocks in its section 12, or that
section's heading, changes what those tests run.

## Scripts

**npm scripts** (`frontend/package.json`): `dev`, `build`, `lint`, `test`, `test:watch`
and `preview`, all described above.

**Backend commands**, run from `backend` with the virtual environment's Python. Each has
a docstring that states exactly what it does and refuses; read it before first use.

| Command | Purpose | Writes? | Database it accepts |
|---|---|---|---|
| `python -m app.seed` | Create test employees; `--email` and `--name` for one; `--reset-password` to set passwords again | Yes | The one in `DATABASE_URL` |
| `python scripts\admin_role.py grant --email <email> --reason "<reason>"` (or `revoke`) | Change an account's role and write its audit row. Dry run unless `--apply` | With `--apply` | This machine only, never port 5432, at revision `0012` |
| `python scripts\calendar_sync_status.py` | Counts of sync rows by state, oldest due work, leases. No ids or names | No | This machine only, never port 5432 |
| `python scripts\calendar_sync_retry.py --all-failed` (or `--booking-id <id>`) | Put failed sync rows back to pending. Dry run unless `--apply` | With `--apply` | This machine only, never port 5432 |
| `python scripts\seed_demo_rooms.py` | Insert three demo rooms. Dry run unless `--apply` | With `--apply` | Only `127.0.0.1:5433`, database `booking`, at revision **`0008` exactly** |
| `python scripts\google_connect.py --account <email> --calendar-id <id>` | The one-time Google sign-in that produces a refresh token and writes the three `GOOGLE_*` settings to the local `.env` | Local `.env` only | None |
| `python -m app.check_database_url` | Check the form of a hosted database URL at a hidden prompt, without connecting or printing it | No | None; it never connects |
| `python scripts\migrate_neon.py`, `python scripts\seed_neon.py` | Owner-only production tools, written for an earlier schema state | Yes | A hosted database, typed at a hidden prompt |

Notes:

- `seed_demo_rooms.py` refuses a database at any revision other than `0008`. A database
  set up as this guide describes is at `0012`, so the script will refuse it. Create rooms
  through the Admin tab instead.
- The scripts that accept only a database on this machine cannot be pointed at
  production. That is deliberate. Do not edit a script to loosen its checks.
- `migrate_neon.py` and `seed_neon.py` are not development tools. Do not run them. Both
  are pinned to the schema as it was at revision `0004`, and
  [DEPLOYMENT.md, section 5](../DEPLOYMENT.md) says not to use `migrate_neon.py` for the
  current schema. Anything that connects to the hosted database is the owner's.
- `google_connect.py` handles a credential. Follow
  [REFERENCE.md, "Connecting, once"](REFERENCE.md#connecting-once) and use a test
  account and a throwaway calendar for development.

## Troubleshooting local setup

| Symptom | Likely cause | What to do |
|---|---|---|
| The API exits at start-up with `LOGIN_THROTTLE_HASH_SECRET is not set` | The value was never added to `.env` | Generate one and add it ([First-time setup](#first-time-setup), step 1) |
| The API exits at start-up with a validation error naming a variable | The settings refuse that value or combination, for example a `DATABASE_URL` without `postgresql+asyncpg://`, or `SESSION_COOKIE_SECURE=false` with a non-local origin | Fix the named variable. The message says what is expected and never prints the value |
| `REGISTRATION_ENABLED=true needs these settings too: ...` | Registration was switched on without its mail settings | Set the listed variables, or switch registration off |
| `docker compose up` fails because the port is in use | Something else listens on `5433` | Stop it, or change `POSTGRES_PORT` and the port in both database URLs to match |
| Connection refused when starting the API, migrating or testing | The container is not running, or the URLs' port or credentials do not match the `POSTGRES_*` values | `docker compose ps`; check that `.env` is consistent |
| Database tests fail because `booking_test` does not exist | The data volume predates the init script, which runs only when the volume is first created | The database is created by the one statement in `docker/postgres/init-test-db.sql`. The repository has no command for adding it to an existing volume: see the note below the table |
| `Refusing to run the database tests: ...` | `TEST_DATABASE_URL` does not end in `_test`, or may be the same database as `DATABASE_URL` | Correct `TEST_DATABASE_URL`. Do not disable the check |
| Database tests are reported as skipped | `TEST_DATABASE_URL` is not set | Set it: the template has it in `.env`; see the note on roadmap rule 8 under [Tests](#tests) |
| `relation "employees" does not exist` when seeding or signing in | Migrations have not been applied | `alembic upgrade head` |
| Sign-in and bookings answer `403` with `Cross-origin request refused.` | The page's origin is not exactly one of `CORS_ORIGINS` (for example `127.0.0.1:5173` instead of `localhost:5173`, or a changed `ATRIUM_DEV_PORT`) | Open the app at the listed origin, or add the origin to `CORS_ORIGINS` and restart the API |
| The frontend shows "server is starting" messages or network errors | The backend is not running on the address in `ATRIUM_API_PROXY` (default `http://127.0.0.1:8000`) | Start the backend, or correct the variable |
| `npm run dev` fails because the port is busy | Another dev server holds `5173`; the port is strict on purpose | Stop the other server, or set `ATRIUM_DEV_PORT` and add that origin to `CORS_ORIGINS` |
| Sign-in answers `429` | Too many failed attempts in the window (`LOGIN_RATE_WINDOW_SECONDS`, default 900 seconds) | Wait for the window to pass |
| A password for a local test account is forgotten | | `python -m app.seed --reset-password` (local databases only) |
| `admin_role.py` or a sync script answers "refused" | The database is not on this machine, uses port 5432, or is not at a revision the script knows | Use the local container on 5433, migrated to head |
| `seed_demo_rooms.py` refuses | The database is not at revision `0008` | Expected at head. Create rooms in the Admin tab |
| `alembic downgrade` refuses | The database holds data the downgrade would lose | Stop. The refusal is the designed behaviour. See the note below the table |
| Bookings show "Google Calendar not updated" locally | The three `GOOGLE_*` settings are set and the token is invalid or expired | Remove the three settings and restart, or reconnect with a test account |

**Starting a local database again.** The repository documents no procedure for resetting
or recreating a local database, and roadmap rule 9 says never to reset, drop, truncate
or recreate a working database. A database on a fresh clone that holds nothing you need
is a different case from a working one, but the decision is still yours to check, not
this guide's to make: if you believe a local database must be rebuilt, confirm with the
project owner first, and never apply such a step to any database that is not a
disposable one on your own machine.

## Safe development practices

The project's standing rules are in the
[master roadmap, section 16](ATRIUM_MASTER_ROADMAP.md#16-development-and-safety-rules).
Read them before a first change. The ones that shape daily work:

**Do**

- Work on a branch, never directly on `deploy/render-neon-brevo`. Stage, commit, push,
  merge or open a pull request only when the owner asks for it (rule 3).
- Prepare each change separately, show its complete diff for review, and apply it only
  after approval. Then run Ruff and review `git diff` (rule 2).
- Keep the server as the authority. A rule checked in the frontend must also be checked
  by the API, and a rule that must never break belongs in the database too.
- Keep documentation, tests and code in step: the API reference, the fake API and the
  frontend types when a contract changes; the data model document when the schema
  changes.
- Use fictional data in tests, examples and documentation: `example.com` addresses,
  invented names.
- Treat a refusal from a script, a start-up check or a test guard as information. Each
  one exists because of a specific risk.
- Show that existing dependencies cannot do the job before proposing a new one
  (rule 16).
- Preserve the booking dialog's safety behaviour and its tests in any UI work (rule 17).

**Never**

- Point a local `.env`, a test run, Alembic or a script at the production database, or
  use any production credential locally.
- Deploy, run a production migration, change a production setting or run production SQL.
  These are owner-run, from the reviewed procedures in
  [DEPLOYMENT.md](../DEPLOYMENT.md).
- Add a way around a safeguard: a default or bootstrap administrator, a setting or route
  that grants a role, a registration mode that skips the email, a switch that disables
  the origin check, sign-in throttling or the overlap constraint.
- Weaken `ssl=verify-full`, the test-database guard, or a script's database checks.
- Edit or delete `admin_audit` rows, or drop the trigger that protects them, outside a
  migration that has been reviewed for exactly that.
- Change migrations `0001` to `0012`. Add a new revision, reviewed in full, with upgrade
  and downgrade tests (rule 7).
- Reset, drop, truncate or recreate a working database (rule 9).
- Send real email or change a real Google Calendar without the owner's explicit
  go-ahead (rule 13).
- Commit `.env`, an OAuth client file, a token, a password or a real person's details.
- Log a secret, a token, an email address or booking content.
- Describe a proposal as built. Find a Room was cancelled and is not to be reintroduced
  as a current feature.
