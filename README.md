# Atrium

Atrium is a meeting-room booking system for a single office. Employees sign in, see when
each room is free, book a room and manage their own bookings. Office Administrators manage
the rooms, see and cancel any booking, and review an audit trail of every administrative
change. Bookings can also appear in a shared Google Calendar.

It replaces informal arrangements (messages, spreadsheets, asking around) with one shared
schedule. The database enforces that a room cannot be double-booked. It is used by the
office's employees and its Office Administrators. Atrium is an internal tool.

## Key features

**For employees**

- Sign-in with a work email and password. Sessions are server-side, and failed sign-ins
  are throttled.
- Optional self-registration, confirmed by an emailed link. It is off by default.
- Room Schedule with a Day view of every active room and a Week view of one room, a
  current-time marker and room details (capacity and amenities).
- Booking a free time with a title, room, start and end, and optionally an attendee count
  and a private description. Times that are taken, in the past or off the 30-minute grid
  are refused, and the database rejects overlapping bookings in the same room.
- Booking details and cancellation. Cancelled bookings are kept in the history.
- My Bookings, split into "Upcoming" and "Past & cancelled".
- Layouts for desktop, tablet and phone.

**For Office Administrators** (an **Admin** tab, shown only to them)

- All bookings of all employees, with filters for date, room, status and text.
- Cancelling a booking on someone's behalf with a reason, which the booker sees.
- Creating, editing, deactivating and reactivating rooms.
- Room utilisation over office hours.
- An append-only audit trail of every administrative change.

**Integrations**

- Google Calendar sync (optional): each confirmed booking gets an event in one shared
  calendar, and the event is removed when the booking is cancelled. Failed attempts are
  retried in the background.

Not built: editing or rescheduling a booking, password reset, and employee management in
the app. See [Current status and limitations](#current-status-and-limitations).

## Screenshots

These screenshots show the real application with synthetic data from the frontend
test suite's fake API (`frontend/src/test/fakeApi.ts`). The accounts are fictional
`example.com` addresses, and no real employee or meeting appears.

![Day view of the Room Schedule: four rooms side by side with booked and free times and a current-time line](docs/images/day-schedule.png)

![New booking dialog for the Meeting Room with title, room, date, start, end, attendees and description fields](docs/images/booking-dialog.png)

![My Bookings page listing upcoming bookings grouped by day, with room, duration, attendee count and status](docs/images/my-bookings.png)

![Admin audit trail listing room creations, a room edit, a booking cancellation with its reason and a role grant](docs/images/admin-audit-trail.png)

## Architecture

```mermaid
flowchart LR
    browser["Browser<br/>React + TypeScript single-page app"]

    subgraph api["FastAPI application (one process)"]
        routes["REST API /api/v1<br/>auth, rooms, availability,<br/>bookings, admin, health"]
        static["Built web app<br/>(hosted deployments only)"]
        worker["Calendar sync worker<br/>(background task, only when sync is on)"]
    end

    db[("PostgreSQL<br/>employees, sessions, rooms, bookings,<br/>calendar_sync, admin_audit")]
    google["Google Calendar API"]
    mail["Brevo HTTPS API or SMTP"]

    browser -- "JSON, session cookie" --> routes
    browser -- "HTML, JS, CSS" --> static
    routes -- "SQLAlchemy (asyncpg)" --> db
    routes -- "one immediate attempt" --> google
    routes -- "registration emails" --> mail
    worker -- "claims due sync rows" --> db
    worker -- "create, delete and check events" --> google
```

- **Frontend** (`frontend/`): a React and TypeScript single-page app built with Vite. It
  talks only to `/api/v1`. During development the Vite server forwards `/api` to the
  backend. In the hosted deployment, FastAPI serves the built files from the same origin.
- **Backend** (`backend/app/`): FastAPI with async SQLAlchemy. It checks every rule
  (sessions, roles, booking times, capacity and the `Origin` of state-changing requests)
  on the server.
- **Database**: PostgreSQL 16 or newer. A per-room exclusion constraint guarantees that
  bookings in the same room never overlap. Schema changes are Alembic migrations, applied
  by hand.
- **Google Calendar sync**: in the same transaction as a booking or cancellation, the
  API records the calendar change that is needed, then makes one attempt at once. A
  background task in each API process retries anything still due, using row leases in
  PostgreSQL. It runs only when all three `GOOGLE_*` settings are set. The booking is
  committed before Google is called, so Google can neither prevent nor undo it. The
  request may then wait up to 10 seconds for that one immediate attempt; any sync work
  still outstanding continues in the background.
- **Email** is used only for self-registration links: Brevo's HTTPS API in production,
  or SMTP.

## Technology stack

| Area | Technologies (versions from the lock and constraint files) |
|---|---|
| Frontend | React 19.3, TypeScript 5.8, Vite 6.4, React Router 7, TanStack Query 5, Tailwind CSS 4.3; self-hosted DM Sans font |
| Backend | Python 3.13 (3.12 or newer supported), FastAPI 0.165, Uvicorn 0.55, SQLAlchemy 2.1 with asyncpg 0.32, Pydantic Settings 2.16, argon2-cffi 25.1 |
| Database | PostgreSQL 16 (local Docker Compose) and 18.7 (production on Neon); Alembic 1.20 migrations; `btree_gist` extension |
| Testing and quality | pytest 9 with pytest-asyncio and HTTPX; Vitest 3 with Testing Library and jsdom; Ruff; ESLint 9; `tsc` |
| Infrastructure | Docker (one image with the frontend build and the API), Render web service, Neon PostgreSQL, Brevo email, GitHub Actions CI |

Exact backend versions are pinned in `backend/constraints.txt`, and frontend versions in
`frontend/package-lock.json`.

## Project structure

```
backend/
  app/              FastAPI application
    api/            HTTP routes: auth, registration, rooms, availability, bookings, admin, health
    auth/           Passwords, sessions, login throttling, registration tokens
    bookings/       Booking rules, schedule and the booking service
    calendar_sync.py, google_calendar.py   Google Calendar sync worker and API client
    config.py, models.py, main.py          Settings, database models, application setup
  alembic/          Database migrations 0001 to 0012
  scripts/          Operator tools (Google sign-in, admin role, sync status), local use only
  tests/            Backend test suite (needs PostgreSQL)
frontend/
  src/pages/        Sign-in, sign-up, Room Schedule, My Bookings, Admin
  src/components/   Schedule grid, booking dialogs and shared UI
  src/api/          Typed API client
  src/test/         Frontend test suite and the in-memory fake API
docker/             Initialisation script for the local PostgreSQL container
docs/               Technical reference, roadmap, history, images
.github/workflows/  CI
Dockerfile, render.yaml   Hosted deployment (see DEPLOYMENT.md)
```

## Getting started

The commands below are for PowerShell on Windows, which this project is developed on.
On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.
Start in a PowerShell terminal at the repository root (the folder that contains this
README). Steps 1 to 3 run in that terminal.

### Prerequisites

- Docker Desktop, for the local PostgreSQL container.
- Python 3.13 (3.12 or newer is supported).
- Node.js 22, the version CI and the Docker image use.

### 1. Configuration

```powershell
Copy-Item .env.example .env
```

`.env.example` documents every setting, and the copy works for local development as it is
with one exception: the API will not start until `LOGIN_THROTTLE_HASH_SECRET` is set.
Generate a value and add it to `.env` as `LOGIN_THROTTLE_HASH_SECRET=...`:

```powershell
py -3.13 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep `.env` out of version control (Git already ignores it). The database password in
`.env.example` is for the local container only.

### 2. Database

```powershell
docker compose up -d --wait
```

This starts PostgreSQL 16 on `127.0.0.1:5433` with two databases: `booking` for
development and `booking_test` for the automated tests.

### 3. Backend

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" -c constraints.txt
.\.venv\Scripts\alembic.exe upgrade head
```

Create test employees. You are asked for one password, at least 12 characters, which is
shared by `employee1@example.com`, `employee2@example.com` and `employee3@example.com`:

```powershell
.\.venv\Scripts\python.exe -m app.seed
```

`python -m app.seed --email "name@example.com" --name "Full Name"` adds one employee, and
`--reset-password` sets the password again. To make an employee an Office Administrator
locally, use `scripts/admin_role.py` (see
[Office Administrators](docs/REFERENCE.md#office-administrators)).

### 4. Frontend

Step 3 left the first terminal in `backend`. Open a new PowerShell terminal at the
repository root, then:

```powershell
cd frontend
npm ci
```

### 5. Run

Open two new PowerShell terminals, both at the repository root.

**Terminal 1 (backend):** the API on http://127.0.0.1:8000, with interactive docs at
`/docs`.

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-proxy-headers
```

**Terminal 2 (frontend):** the web app on http://localhost:5173.

```powershell
cd frontend
npm run dev
```

Open http://localhost:5173 and sign in as one of the seeded employees. To run a second
checkout alongside, set `ATRIUM_DEV_PORT` and `ATRIUM_API_PROXY` before `npm run dev`.

Google Calendar sync and registration are off unless configured. See
[Google Calendar](docs/REFERENCE.md#google-calendar) and
[Registration](docs/REFERENCE.md#registration-optional-off-by-default) before enabling
either. A development API with Google settings changes a real calendar.

## Testing and quality checks

### Local checks

Each block below starts in a PowerShell terminal at the repository root. Use a separate
terminal for each, or return to the root before the second.

**Backend** (needs the database container; uses `booking_test` only):

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check .
```

**Frontend:**

```powershell
cd frontend
npm test              # Vitest
npm run lint          # ESLint
npx tsc -b --noEmit   # type check
npm run build         # type check and production build
```

The backend tests empty their tables after every test. To protect your data, they refuse
to start unless `TEST_DATABASE_URL` names a database ending in `_test` that cannot be the
same as `DATABASE_URL`. The frontend tests never call a server: they run against the
in-memory fake API. No automatic formatter is configured; Ruff (line length 100) and
ESLint are the style checks.

### Continuous integration

`.github/workflows/ci.yml` runs on every pull request to and push on
`deploy/render-neon-brevo`. It needs no secrets and never reaches Neon or Render:

- **Backend**, on PostgreSQL 16 and 18.7: installs the pinned dependencies and runs the
  whole suite against a throwaway database on the runner. It fails if any test module did
  not run, or if any test failed or was skipped.
- **Frontend**, on Node.js 22: `npm ci`, type check, lint, tests and production build.

## Current status and limitations

These are the last recorded observations, dated 2026-12-14 or earlier (details and
evidence are in the [master roadmap](docs/ATRIUM_MASTER_ROADMAP.md)). They have not been
re-checked since, and the repository cannot show what production is set to today: the
current state of registration, Google Calendar sync and its token requires owner
verification.

- **Production** ran on Render with a Neon PostgreSQL database at schema revision 0012
  and Brevo for email. Deployments and migrations are manual and owner-run. The first
  Office Administrator and four rooms (Classroom, Meeting Room, Workspace and Focus Room)
  were set up on 2026-12-13. Classroom's capacity was unset.
- **Google Calendar sync was switched on on 2026-12-14.** The OAuth app was External and
  in Testing mode, so its refresh token expires seven days after each sign-in, and sync
  fails until the owner reconnects
  ([DEPLOYMENT.md, section 11](DEPLOYMENT.md#11-google-calendar-sync-design-g15-optional-off-by-default)).
  No later sign-in is recorded in this repository. A permanent arrangement awaits a
  decision (D7, D17).
- **Registration was left on temporarily** in production (observed 2026-12-14), by the
  owner's decision, until the supervisor has evaluated Atrium. While it is on, anyone who
  reaches the sign-up page can create an employee account. The onboarding policy is open
  (D15).
- **No backfill:** bookings made before Google Calendar sync was switched on
  (2026-12-14) have no calendar events (D8).
- **Decisions outstanding** include company booking policies (D5), password reset (D6),
  employee management (D4) and separate database roles to protect the audit trail (D10).
  See [section 13 of the roadmap](docs/ATRIUM_MASTER_ROADMAP.md#13-outstanding-decisions).
- **V2 is not complete.** The deployed milestone meets its go-live criteria, but the V2
  scope criteria and open decisions remain.

## Documentation

| Document | Contents |
|---|---|
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Local development: setup, configuration, migrations, tests, checks, scripts and troubleshooting |
| [docs/OPERATIONS_RUNBOOK.md](docs/OPERATIONS_RUNBOOK.md) | Diagnosing a running service: symptoms, safe checks, who may act, and when to escalate |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the system works: components, request and booking flows, sessions, Google Calendar sync, trust boundaries and operational limits |
| [docs/DATA_MODEL.md](docs/DATA_MODEL.md) | Database tables, constraints, how double-booking is prevented, and the migration history |
| [docs/API_REFERENCE.md](docs/API_REFERENCE.md) | Every HTTP endpoint: access, parameters, responses and errors |
| [docs/REFERENCE.md](docs/REFERENCE.md) | Technical reference: API, authentication, Google Calendar internals, configuration, migrations, requirements for self-managed hosting |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Production on Render, Neon and Brevo: configuration, migrations, administrators, Google Calendar operations and routine checks |
| [docs/ATRIUM_MASTER_ROADMAP.md](docs/ATRIUM_MASTER_ROADMAP.md) | Authoritative status, decisions, open items and development rules |
| [docs/FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md](docs/FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md) | Proposed future direction: an assessment of the product, interface and architecture with prioritised proposals. A proposal, not approved |
| [docs/ux/ROOM_DISCOVERY.md](docs/ux/ROOM_DISCOVERY.md) | Room Discovery product decisions (feature cancelled 2026-12-13) |
| [docs/V2_SPEC.md](docs/V2_SPEC.md) | Original V2 design draft (historical) |
| [docs/RELEASE_HANDOFF_CYCLE5.md](docs/RELEASE_HANDOFF_CYCLE5.md), [docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md](docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md), [docs/FULL_PRODUCT_COMPLETION_CYCLE7.md](docs/FULL_PRODUCT_COMPLETION_CYCLE7.md), [docs/FINAL_GIT_REVIEW_CYCLE8B.md](docs/FINAL_GIT_REVIEW_CYCLE8B.md) | Review and release records from earlier cycles (historical) |

Code comments and start-up error messages that say "see README, *section*" (for example
"Login protection", "Registration" or "Google Calendar") refer to sections now in
[docs/REFERENCE.md](docs/REFERENCE.md), under the same headings.
