# Atrium architecture

Atrium is an internal meeting-room booking system: a React single-page app, a FastAPI
backend and a PostgreSQL database, with optional Google Calendar sync and optional
self-registration by email. This document explains how those parts work together, for a
developer who is new to the project.

It describes the code as it is in the repository. It does not describe a design that is
planned, and it does not vouch for the state of any running deployment: production facts
appear only in [one dated section](#last-recorded-production-observations).

> **Integration status (2026-12-31): three behaviours described here are not on the
> deployed branch yet.** They are in the code of the feature branch
> `feat/atrium-ux-foundations` at `43a7e51`, and **not** in `deploy/render-neon-brevo`,
> so the production application does not have them:
>
> 1. The `calendar_sync=pending|failed` filter on `GET /admin/bookings`, with the
>    calendar state marks in Admin → All bookings.
> 2. Health counting a failed calendar sync only while its booking has not ended.
> 3. Google refusing the stored credentials: the booking's sync stays pending without
>    using a retry attempt, and health reports `degraded` until a sync succeeds.
>
> In this document it is the description of an expired or revoked refresh token in the Google Calendar retry rules; on the deployed branch such a failure is retried like any other and uses the booking's attempts. Everything else in this document describes the deployed
> branch as well. The pull request that added this text changed documentation only: it
> neither integrates nor deploys that code. **Remove or revise this note in the same
> change that integrates the feature branch.**

Related documents:

- [API_REFERENCE.md](API_REFERENCE.md): every endpoint, with request and response shapes.
- [DATA_MODEL.md](DATA_MODEL.md): tables, constraints and the migration history.
- [REFERENCE.md](REFERENCE.md): settings, sign-in protection and Google Calendar in
  operational detail.
- [DEPLOYMENT.md](../DEPLOYMENT.md): production on Render, Neon and Brevo.
- [ATRIUM_MASTER_ROADMAP.md](ATRIUM_MASTER_ROADMAP.md): status, decisions and open items.

## Contents

- [System overview](#system-overview)
- [Components and responsibilities](#components-and-responsibilities)
- [Runtime and deployment](#runtime-and-deployment)
- [The path of a request](#the-path-of-a-request)
- [Authentication and sessions](#authentication-and-sessions)
- [Bookings](#bookings)
- [Administrators and the audit trail](#administrators-and-the-audit-trail)
- [Google Calendar sync](#google-calendar-sync)
- [Registration and email](#registration-and-email)
- [Configuration](#configuration)
- [Trust boundaries](#trust-boundaries)
- [Health, logging and operational limits](#health-logging-and-operational-limits)
- [What is implemented, optional and not built](#what-is-implemented-optional-and-not-built)
- [How behaviour is verified](#how-behaviour-is-verified)
- [Source map](#source-map)

## System overview

```mermaid
flowchart TB
    browser["Browser<br/>React single-page app"]

    subgraph process["One API process (Uvicorn)"]
        direction TB
        sec["SecurityHeadersMiddleware"]
        origin["OriginCheckMiddleware"]
        cors["CORSMiddleware"]
        limit["RequestBodyLimitMiddleware"]
        router["Router: API routes under /api/v1<br/>(an unknown /api path gets a JSON 404)"]
        fallback["Frontend fallback: built web app<br/>(hosted deployments only)"]
        worker["Calendar sync worker<br/>(only when sync is configured)"]
        sec --> origin --> cors --> limit --> router
        router -. "unmatched GET or HEAD, non-API path" .-> fallback
    end

    db[("PostgreSQL")]
    google["Google Calendar API"]
    mail["Brevo HTTPS API or SMTP"]

    browser -- "HTTPS, session cookie" --> sec
    router -- "SQLAlchemy, asyncpg" --> db
    router -- "one immediate attempt" --> google
    router -- "registration email" --> mail
    worker -- "claims due rows" --> db
    worker -- "create, delete, check events" --> google
```

There is one deployable unit. In a hosted deployment the same process serves the API and
the built frontend from one origin, so the session cookie is first-party. The only
persistent state is in PostgreSQL. Google Calendar and email are optional integrations
that the application can run without.

Technology and exact versions are listed in the
[README](../README.md#technology-stack). In short: React 19 with TypeScript, Vite,
React Router and TanStack Query; Python 3.13 with FastAPI, async SQLAlchemy and asyncpg;
PostgreSQL 16 or newer with Alembic migrations.

## Components and responsibilities

### Frontend (`frontend/`)

A single-page app. It holds no authority: everything it checks is checked again by the
server.

- **Routes** (`src/App.tsx`): `/login`, `/signup` and `/register/complete` are public.
  `/` (Room Schedule), `/bookings` (My Bookings) and `/admin` sit inside
  `ProtectedLayout`, which sends a signed-out visitor to `/login`. Any other path
  redirects to `/`.
- **One API client** (`src/api/client.ts`): every request goes through `apiRequest`,
  which sends the cookie (`credentials: 'include'`), applies a 30-second timeout and
  turns every failure into an `ApiError` with a kind (`network`, `unauthorized`,
  `conflict`, `not_found`, `invalid`, `server`). The code never reads or stores the
  session token.
- **Server state** is held by TanStack Query. A `401` on any request clears the session
  and every cached query, which shows the sign-in page. Cached data is also dropped
  whenever the signed-in employee changes, so one person's data is never shown under
  another's session (`src/queryClient.ts`).
- **Returning to the tab** re-checks `/auth/me` before anything refreshes, because the
  cookie is shared between tabs and another tab may have signed someone else in
  (`src/auth/sessionCheck.ts`).
- **Screens**: Room Schedule has a Day view of every active room and a Week view of one
  room; phones show one room's day. The booking dialog offers only start and end times
  built from the room's free intervals. My Bookings lists upcoming and past bookings.
  The Admin page has sections for bookings, rooms, utilisation and the audit trail, and
  is shown only when the session's role is `admin`.

How the frontend handles slow and failing requests:

| Situation | Behaviour |
|---|---|
| A gateway error (`502` to `504`) or a non-JSON success | Treated as "the server is starting". Read queries retry up to 4 times, 3 seconds apart |
| No response, or a timeout | A network message. A timed-out change warns that it may still have been saved |
| Loading for more than 4 seconds | A note that the server may be waking up |
| `409` on booking | The form reports the conflict and the schedule is refreshed |
| A booking's `calendar_sync` is `pending` | The booking is re-read every 10 seconds until it settles |
| An error while rendering | One error boundary shows a recovery screen with Reload |

One constant couples the frontend to configuration: the office time zone is fixed in
`src/lib/time.ts` (`Asia/Kuwait`) and must match the backend's `OFFICE_TIMEZONE`. The
calendar grid also assumes a zone without daylight saving.

### Backend (`backend/app/`)

| Module | Responsibility |
|---|---|
| `main.py` | Builds the app: start-up checks, middleware, routers, the sync worker's lifetime |
| `config.py` | Every setting, loaded from the environment, with validation that refuses unsafe combinations |
| `db.py` | The async engine, one database session per request, the naming convention for constraints |
| `models.py` | SQLAlchemy models for the seven tables |
| `api/` | HTTP handlers: `health`, `auth`, `registration`, `rooms`, `availability`, `bookings`, `admin` |
| `auth/` | Password hashing, sessions, the route dependencies, sign-in throttling, registration tokens |
| `bookings/` | Time rules (`rules.py`), day windows and intervals (`schedule.py`), database operations (`service.py`) |
| `admin.py` | Administrator operations, each with its audit row |
| `calendar_sync.py` | Sync state, leases, retries, the background worker and its monitoring |
| `google_calendar.py` | The calls to Google: create, delete and check one event |
| `mail.py` | Sending email through Brevo's API or SMTP |
| `origin_check.py`, `security_headers.py`, `body_limit.py` | The three custom middleware |
| `frontend.py` | Serves the built web app in hosted deployments |
| `seed.py`, `check_database_url.py` | Command-line helpers run with `python -m` |

`backend/scripts/` holds operator tools that are run by hand and are not part of the
running service. Each refuses any database that is not on the local machine, except the
two Neon helpers, which take a URL at a hidden prompt.

### Database

PostgreSQL holds all state. Several rules are enforced by the database itself, so they
hold even for writes that bypass the application: no overlapping confirmed bookings in a
room, sessions deleted when an account's active flag changes, and no update or delete of
audit rows. See [DATA_MODEL.md](DATA_MODEL.md).

### External services

| Service | Used for | Required |
|---|---|---|
| Google Calendar API | One event per confirmed booking in one shared calendar | No. Off unless all three `GOOGLE_*` settings are set |
| Brevo HTTPS API, or SMTP | The registration link email | Only when `REGISTRATION_ENABLED=true` |

The backend calls both with Python's standard library, which does not follow redirects,
so credentials reach only the intended hosts.

## Runtime and deployment

### Local development

- PostgreSQL 16 runs in Docker Compose (`docker-compose.yml`), bound to `127.0.0.1`. An
  init script creates a second database for tests.
- The backend runs with `uvicorn app.main:app --reload` and serves only `/api/v1`.
- The frontend runs on Vite's dev server, which forwards `/api` to the backend
  (`frontend/vite.config.ts`), so the browser sees one origin.
- Migrations are applied by hand with `alembic upgrade head`.

Step-by-step commands are in the [README](../README.md#getting-started).

### Hosted deployment, as the repository defines it

- **One container image** (`Dockerfile`), built in three stages: the frontend build, the
  backend's Python packages at the pinned versions, and a runtime stage that copies both
  in. It runs as an unprivileged user. No secret is used at build time.
- **One process**: `uvicorn` with `--workers 1` and `--proxy-headers`. The image sets
  `FRONTEND_DIST_DIR`, so the API also serves the web app
  (`backend/app/frontend.py`): a file from the build if the path names one, `index.html`
  for a page path, and JSON `404` for unknown paths under `/api`.
- **`render.yaml`** describes one free Docker web service in Render's Frankfurt region.
  Its health check is `/api/v1/health/live`, which never touches the database.
  Automatic deploys are off. Secrets are typed into Render's dashboard and are not in
  the file.
- **Migrations are not run by the image or at start-up.** The image contains the Alembic
  files so that they can be run from it, but applying a migration is a manual, reviewed
  step ([DEPLOYMENT.md, section 5](../DEPLOYMENT.md)).
- **CI** (`.github/workflows/ci.yml`) runs on pull requests and pushes to
  `deploy/render-neon-brevo`. It tests and builds. It does not deploy, and it has no
  access to any hosted service.

### Last-recorded production observations

Everything in this section is a dated record copied from
[DEPLOYMENT.md](../DEPLOYMENT.md) and the
[master roadmap, section 12.2](ATRIUM_MASTER_ROADMAP.md). Nothing in production was
checked while writing this document, and the repository cannot show what production is
set to today.

- Production ran on a Render Free Docker web service, a Neon PostgreSQL 18.7 database
  and Brevo for email.
- The schema was at revision `0012`, verified by the owner's helper on 2026-12-12. The
  application was deployed by hand on 2026-12-13 (owner-reported).
- Google Calendar sync was enabled in production on 2026-12-14, and health then reported
  `calendar_sync: ok`. The OAuth app was External and in Testing, so its refresh token
  expires seven days after each sign-in. No later sign-in is recorded in the repository.
  Whether sync works now requires owner verification.
- Registration was last observed enabled on 2026-12-14, left on temporarily by the
  owner's decision. Its current setting requires owner verification.
- Which database role the production API connects as is not recorded and requires owner
  verification.

Owner-reported checks are manual checks. They are not automated test evidence.

## The path of a request

Middleware runs in this order for every request (`backend/app/main.py`):

1. **Security headers** (outermost application middleware). Adds
   `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` and
   `Content-Security-Policy: frame-ancestors 'none'`, and `Strict-Transport-Security`
   when `HSTS_SECONDS` is set, to every response that passes back through it. That
   covers handlers' answers, validation errors and the refusals made by the middleware
   below it (the origin check's `403`, the body limit's `413` and `400`, CORS preflight
   replies). A header that a response has already set is left as it is, which is how the
   web app's own responses keep the stricter policy set by `frontend.py`. One case is
   not covered: an unhandled exception is answered by Starlette's
   `ServerErrorMiddleware`, which sits outside all application middleware, so that
   framework-generated `500` carries none of these headers.
2. **Origin check.** For `POST`, `PUT`, `PATCH` and `DELETE`, an `Origin` header that is
   not exactly one of `CORS_ORIGINS` is refused with `403` before routing,
   authentication or reading the body. This is the protection against cross-site request
   forgery.
3. **CORS.** Allows credentialed requests from the configured origins only.
4. **Body limit.** Refuses a body over `MAX_REQUEST_BODY_BYTES` (default 64 KiB), by its
   declared length or as it arrives.
5. **Routing.** A handler under `/api/v1`. Where the built web app is installed, a
   `GET` or `HEAD` for a path outside `/api` that no route matched goes to the frontend
   fallback. An unknown path under `/api` is answered with a JSON `404` and is never
   served by the web app; so is any other method on a non-API path.

A handler then receives its dependencies from FastAPI: the settings, a database session
for this request, and, on protected routes, the signed-in employee. Pydantic validates
the request body before the handler runs. Handlers keep business rules out of the HTTP
layer: booking rules are pure functions in `bookings/rules.py`, and database work is in
`bookings/service.py` and `admin.py`.

Database connections come from a pool that checks each connection before use
(`pool_pre_ping`), so the first request after an idle database has dropped its
connections does not fail. Opening a connection is given 10 seconds.

Start-up refuses unsafe configurations before the server accepts requests. Settings
validation rejects, among other things, a database URL without the asyncpg driver, a
remote database without `ssl=verify-full`, a wildcard CORS origin, and an insecure
cookie on anything but local `http`. `main.py` additionally requires
`LOGIN_THROTTLE_HASH_SECRET`, every registration setting when registration is on, and a
readable OAuth client file when Google Calendar is configured.

## Authentication and sessions

Employees sign in with a work email and password. There is no single sign-on and no
token-based API access.

**Signing in** (`api/auth.py`, `auth/password_login.py`, `auth/throttle.py`):

1. The attempt is counted against the source address, then against the email, and the
   counters are committed before any password work. An attempt over either limit is
   answered `429` and never reaches hashing.
2. The password is checked with Argon2id on a small dedicated thread pool. No database
   connection is held during hashing. An unknown email is checked against a dummy hash,
   so every failure takes the same work and gets the same `401`. If the pool and its
   queue are full, the answer is `503` and the attempt is given back.
3. The employee's row is locked and re-read, to catch a password reset or deactivation
   that happened during hashing. Then the attempt is given back and a session is created.

**The session** (`auth/sessions.py`): a random token is set in an `HttpOnly`,
`SameSite=Lax` cookie named `mrb_session`. The database stores only the token's SHA-256
hash and an expiry. The lifetime is fixed at `SESSION_HOURS` from sign-in and is not
extended by use.

**Each request** (`auth/dependencies.py`): the cookie's token is hashed and looked up
together with its employee in one query that also requires an unexpired session and an
active account. A miss is `401`. Administrator routes then check the role on the
employee row just read, so a revoked role stops working at the next request. Nothing
about the role is stored in the session or the cookie.

**Ending a session**: signing out deletes the row. Deactivating or reactivating an
account deletes all of its sessions through a database trigger. Expired rows are cleaned
up whenever anyone signs in.

**Throttling** counts failed sign-ins per address and per email in a fixed window,
shared by every process through the `login_throttles` table. Only keyed hashes of the
address and email are stored. The source address is the connecting peer unless
`TRUSTED_PROXIES` or `CLIENT_IP_HEADER` is configured; getting that wrong behind a
proxy either throttles everyone together or lets a client choose its address
([DEPLOYMENT.md, section 3](../DEPLOYMENT.md)).

There is no password reset in the application. An account's password can be set again
only with the seed script, which also signs the account out everywhere.

## Bookings

A booking reserves one room for `[start_at, end_at)` and belongs to the employee who
made it. It is either `confirmed` or `cancelled`. Bookings are never edited and never
deleted.

### Creating a booking

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant D as PostgreSQL
    participant G as Google Calendar
    B->>A: POST /api/v1/bookings
    A->>A: Validate fields, then time rules
    A->>D: Begin, take the advisory lock for the room
    A->>D: Read the room FOR SHARE, check attendee count and overlap
    A->>D: Insert the booking (exclusion constraint checked)
    opt Calendar sync is on
        A->>D: Insert calendar_sync row, desired present
    end
    A->>D: Commit
    opt Calendar sync is on
        A->>D: Take the lease on the sync row
        A->>G: Create the event (wait up to 10 seconds)
        G-->>A: Answer
        A->>D: Record the outcome
    end
    A-->>B: 201 with the booking and calendar_sync
```

The checks run from cheapest to strictest, and the first failure decides the answer:

1. **Field validation** by the request model. Unknown fields are refused, so a client
   cannot send an owner or a status.
2. **Time rules** (`bookings/rules.py`): end after start, on the slot grid, not in the
   past, within the technical maximum length, and within each optional policy that is
   configured (office hours, working days, maximum length, advance limit). All
   wall-clock rules are evaluated in the office time zone.
3. **The room**, under a transaction-scoped advisory lock so that requests for the same
   room take turns: it must exist and be active, and an attendee count must fit its
   capacity.
4. **Overlap**, by a query first so that the answer is a clear `409`.
5. **The exclusion constraint** on insert. This is the guarantee. The earlier steps
   exist to give good messages.

Details of the constraint and the locks are in
[DATA_MODEL.md](DATA_MODEL.md#how-double-booking-is-prevented).

### Reading the schedule

`GET /availability` returns one room's confirmed bookings for one day and the day's free
and booked intervals, computed by pure functions in `bookings/schedule.py`. Everyone
signed in sees each booking's title, time and booker's name, and nothing else about it.
The frontend builds the Day view from one request per room and the Week view from one
request per day; there is no multi-room endpoint.

### Cancelling

An employee can cancel their own booking until it ends (`DELETE /bookings/{id}`). The
row is kept with status `cancelled`, and the exclusion constraint stops applying to it,
so the time is free at once. An administrator can cancel anyone's booking with a reason,
which the booker then sees.

## Administrators and the audit trail

There are two roles, stored in `employees.role`: `employee` and `admin` (the "Office
Administrator").

- **Granting the role is not an application feature.** No route, registration field or
  setting can set it. It is changed by `scripts/admin_role.py` on a local database or by
  the reviewed SQL in
  [DEPLOYMENT.md, section 12](../DEPLOYMENT.md#12-office-administrators-migration-0012)
  in production. Both write an audit row.
- **Every administrator route depends on one check** (`CurrentAdmin`), and a test fails
  if a route under `/admin` lacks it. The frontend hides the Admin screens from
  employees, but that is presentation only.
- **What administrators can do**: see every booking with the booker's name and email,
  cancel a booking on someone's behalf, create and edit rooms, deactivate and reactivate
  rooms, read utilisation figures, the audit trail and the configured booking rules.
  They cannot edit bookings, manage employees or change the booking rules.
- **Every change writes one `admin_audit` row in the same transaction as the change**
  (`app/admin.py`). Either both are saved or neither is. A request that changes nothing
  writes no row.
- **The audit table is append-only for the application.** A trigger refuses `UPDATE` and
  `DELETE`. It does not stop the table's owner from truncating the table or dropping the
  trigger; that would need separate database roles, which is an open decision
  (roadmap S9, D10).

Room changes and bookings are coordinated through row locks: a booking reads the room
`FOR SHARE` and an edit or deactivation takes it `FOR UPDATE`, so each waits for the
other. Deactivating a room never cancels or moves its bookings.

## Google Calendar sync

Optional. When all three `GOOGLE_*` settings are set, each confirmed booking gets one
event in one shared calendar, and cancelling the booking deletes the event. The design
is called G1.5 in the code and the roadmap.

**Principles**

- The booking is committed before Google is called. A failure at Google, or no answer
  from it, cannot prevent a booking or undo one that is already committed.
- The request may then wait for Google, for a bounded time. After the commit, the API
  makes one immediate synchronisation attempt and waits up to 10 seconds for it. If the
  attempt has not finished by then, the response reports `calendar_sync: "pending"` and
  the work continues in the background.
- The work a booking implies is recorded in the same transaction as the booking, in the
  `calendar_sync` table. A crash straight after the commit loses nothing.
- Exactly one process works on a booking's event at a time, coordinated through the
  database, with no in-process lock.
- An event carries the booking's title, the room's name, the start and end, and the
  booking's id as private metadata. Nothing about the booker and never the description
  is sent.

**State**

```mermaid
stateDiagram-v2
    [*] --> pending: booking created or cancelled
    pending --> synced: attempt succeeded
    pending --> pending: attempt failed, retried after a delay
    pending --> failed: attempts used up, or an error retrying cannot fix
    failed --> pending: manual retry
    synced --> pending: booking cancelled, manual retry, or event found deleted
    synced --> failed: event id found to hold a different event
```

Each row also has `desired` (`present` or `absent`) and a `revision` that goes up when
`desired` changes or a manual retry is requested. An attempt remembers the revision it
started on. If the revision has moved by the time it finishes, its result is discarded
and the row is due again at once. This is how a cancellation that lands during a create
is handled.

**Who does the work**

- *On the request path*: after a create, cancel or manual retry, the API takes the row's
  lease, makes one attempt and waits up to 10 seconds. If Google is slower, the response
  says `pending` and the attempt finishes in the background.
- *The background worker* (`calendar_sync.worker`): one asyncio task per API process,
  started at start-up only when sync is configured. About every 15 seconds it claims up
  to 10 due rows with `FOR UPDATE SKIP LOCKED` and attempts each. Nothing special
  happens at start-up: rows that are due, and rows whose lease has expired, are exactly
  what it looks for.
- *Leases*: an attempt first sets `lease_token` and `lease_expires_at` (180 seconds) with
  an `UPDATE` that succeeds only if no unexpired lease exists. Outcomes are written only
  by the holder of the lease. If a process stops mid-attempt, its lease expires and
  another round takes the row over.

**Retries and failure**

- A failed attempt is retried after 30 seconds, then 1, 2, 5, 10, 15 and 30 minutes
  (each varied by 10%), up to 8 attempts: about an hour in all. Then the row is `failed`.
- An error that retrying cannot fix (most `4xx` answers) fails at once. Network errors,
  timeouts, `5xx` and rate limits are retried, because someone may fix them.
- An expired or revoked refresh token (the token endpoint answers `invalid_grant`,
  `invalid_client` or `unauthorized_client`) is not the booking's failure: the row
  stays `pending`, no attempt is counted, and it is tried again about every 30 minutes
  until the account is reconnected. The health check says `degraded` meanwhile. That
  signal is kept in the process, so it is unknown again after a restart until the next
  attempt.
- A `failed` row stays failed until the booking's owner retries it
  (`POST /bookings/{id}/calendar-sync`) or an operator requeues it with
  `scripts/calendar_sync_retry.py`.
- Every request to Google has an 8-second timeout. Access tokens are cached in memory per
  process and refreshed from the refresh token as needed.

**Two edge cases the worker handles**

- *Late events.* If a create got no answer or a `5xx`, Google may still have created the
  event. Should the booking then be cancelled, the deletion is repeated at about two
  minutes and again at the end of a window (`GOOGLE_CALENDAR_VERIFY_MINUTES`, default
  15). The window is a heuristic; Google documents no upper bound.
- *Events deleted by hand.* Between rounds the worker checks a few upcoming synced
  bookings, each at most once per `GOOGLE_CALENDAR_CHECK_MINUTES` (default 60). An event
  found deleted is recreated only if `GOOGLE_CALENDAR_RESTORE_DELETED` is on. It is off
  by default, and the booking is then marked `failed` so that someone sees it. The
  restore path has not been verified against the real Google API.

**Limits of this design**

- Idempotency is best effort. The event id is derived from the booking id, so a repeated
  create is normally refused by Google and recognised. Google does not guarantee that
  every collision is detected.
- Bookings made before sync was switched on have no row and no event. Nothing backfills
  them.
- The calendar is written, never read as a source of truth. An event created or edited
  directly in Google has no effect on Atrium.

Operational detail, settings and the sign-in procedure are in
[REFERENCE.md](REFERENCE.md#google-calendar) and
[DEPLOYMENT.md, section 11](../DEPLOYMENT.md#11-google-calendar-sync-design-g15-optional-off-by-default).

## Registration and email

Optional, and off unless `REGISTRATION_ENABLED=true`. While it is off, the registration
endpoints answer `404`, and accounts are created with the seed script.

1. A visitor submits a name and an email address. The answer is the same whether or not
   the address has an account. Requests are throttled per address and per email, and
   each request writes those rate-limit counters to `login_throttles`.
2. After the response is sent, an email goes to that address: a link to finish, or a
   short notice that an account already exists. The email never contains the name that
   was typed, so the form cannot be used to send chosen text to a stranger.
3. The link carries a signed, expiring token in the URL fragment. The token is
   self-contained: no pending-registration record and no token row is stored. The only
   database writes a request causes are the rate-limit counters from step 1.
4. Following the link and choosing a password creates the account as an ordinary, active
   employee. This is the first and only point at which an `employees` row is written.
   The link then no longer works, because the address is taken.

Email is used for nothing else. There are no booking confirmations, reminders or
cancellation notices. Sending is attempted once: a failure is logged without the address
and is not retried, and there is no fallback from one provider to the other.

## Configuration

All configuration is environment variables, read once at start-up by `config.py`. In
development they come from a `.env` file at the repository root, which Git ignores;
`.env.example` lists the names. The full list is in
[REFERENCE.md](REFERENCE.md#configuration) and
[DEPLOYMENT.md, section 2](../DEPLOYMENT.md).

| Kind | Examples | Where it lives |
|---|---|---|
| Secrets | `DATABASE_URL`, `LOGIN_THROTTLE_HASH_SECRET`, `REGISTRATION_TOKEN_SECRET`, `BREVO_API_KEY`, `GOOGLE_OAUTH_REFRESH_TOKEN`, the OAuth client file | The environment only. Never in the repository, never logged, never echoed in error messages |
| Deployment facts | `CORS_ORIGINS`, `APP_BASE_URL`, `SESSION_COOKIE_SECURE`, `HSTS_SECONDS`, `API_DOCS_ENABLED`, `FRONTEND_DIST_DIR` | The environment |
| Booking policy | `OFFICE_TIMEZONE`, `SLOT_MINUTES`, `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `MAX_BOOKING_MINUTES`, `MAX_ADVANCE_DAYS` | The environment. Optional rules are not enforced while unset |
| Data | Rooms, employees, roles | The database |
| Fixed in code | The amenity codes, the HQ room's id, retry timings, the office time zone in the frontend | Source files; changing them is a code change |

Booking policy is therefore changed by a redeploy, not in the application. Administrators
can read it (`GET /admin/policies`) but not change it. The company's actual policies are
recorded in the roadmap as awaiting confirmation.

## Trust boundaries

| Boundary | What is trusted, and what enforces it |
|---|---|
| Browser to API | Nothing from the browser is trusted. The server re-validates every field, takes the booker from the session and reads the role from the database. The frontend's checks are for convenience |
| Other websites | A state-changing request from any origin not in `CORS_ORIGINS` is refused by the origin check. The cookie is `SameSite=Lax` and `HttpOnly` |
| Network edge | The client address used for throttling is the connecting peer unless a proxy setting is configured. Uvicorn believes forwarded headers only from `FORWARDED_ALLOW_IPS` |
| API to database | The API is the only writer in normal operation. The rules that must never break are also database constraints, so they hold for scripts and manual SQL too |
| Database contents | Passwords are stored as Argon2id hashes, session tokens as SHA-256 hashes, and throttle keys as keyed hashes. A copy of the database does not yield credentials or sessions |
| API to Google | Google receives each booking's title, room name, times and id. It does not receive the booker or the description. The OAuth scope is limited to events on calendars the account owns |
| API to the mail provider | The provider receives the recipient's address and the registration link |
| Operators | Role grants and migrations are done outside the application, by hand, from reviewed procedures. The application cannot grant a role |

Two limits are worth knowing. While registration is on and no email domain list is set,
anyone who can reach the sign-up page and receive email can create an employee account;
`REGISTRATION_EMAIL_DOMAINS` narrows that. And every signed-in employee can see the
title, time and booker's name of every booking: there are no private bookings.

## Health, logging and operational limits

**Health.** `/api/v1/health/live` says the process is serving and does no database work.
`/api/v1/health` also reports whether the database answers within 2 seconds and gives one
word for calendar sync: `off`, `ok` or `degraded`. It answers `200` in every case, so a
monitor must read the body.

**Logging.** The application logs through Uvicorn's logger to standard output. It logs a
start-up line on how the database connection is secured (no host or credentials), whether
calendar sync is on, each sync outcome by booking id, a periodic sync summary with
counts, a warning when an account's sign-in limit is crossed (the account identified by a
hash prefix, with the source address of the request that crossed it), and failures to send
email (without the address). Secrets, tokens, email addresses and booking content are kept
out of logs by design. The code sets up no log shipping, metrics endpoint, request
identifiers or error-tracking service.

**Operational limits of the design**

- **One process.** The image runs a single worker. Some state is per process: the sync
  monitor behind `/health`, the access-token cache and the password-hashing queue.
  Correctness does not depend on there being one process, because coordination goes
  through the database, but the health word describes only the process that answered.
- **No scheduled jobs.** Housekeeping happens as a side effect of use: expired sessions
  are removed when someone signs in, expired throttle counters when an attempt is
  counted.
- **Manual migrations and deploys.**
- **No backups in the application.** Backup and restore depend on the database host. The
  self-managed requirements are in
  [REFERENCE.md](REFERENCE.md#5-backups-and-recovery).
- **Sign-in is slow by design.** Argon2id uses about 64 MiB per check, and the number of
  concurrent checks is capped; a burst of sign-ins beyond the queue is answered `503`.
- **A sleeping host.** On a free tier that stops idle services, the first request after
  a pause is slow, and the sync worker does not run while the process is stopped. Rows
  that became due meanwhile are picked up when it starts again.

## What is implemented, optional and not built

| Capability | Status in the code |
|---|---|
| Sign-in, sessions, sign-in throttling | Implemented |
| Rooms, schedule, booking, cancelling, My Bookings | Implemented |
| Administrator screens and API, audit trail | Implemented |
| Self-registration by emailed link | Implemented; optional, off by default |
| Google Calendar sync | Implemented; optional, off by default |
| Restoring a calendar event deleted by hand | Implemented behind a setting that is off; not verified against Google |
| Editing or rescheduling a booking | Not built |
| Password reset, employee management, role management in the app | Not built |
| Multi-day, multi-room `GET /calendar` | Proposed in the V2 design draft; not built |
| Find a Room | **Cancelled** on 2026-12-13; nothing of it is in the code |
| Single sign-on | Not built. The data model keeps identity separate from the sign-in method so that it could be added |

"V2" in older documents names a scope of work, not a version of this system. The roadmap
is explicit that V2 as a whole is not complete.

## How behaviour is verified

| Evidence | What it covers |
|---|---|
| Backend tests (`backend/tests/`, pytest) | Run against a real PostgreSQL. They cover the API, the booking rules, the constraints and triggers, every migration's upgrade and downgrade guards, throttling, the middleware, the sync state machine and worker, and the operator scripts |
| Frontend tests (`frontend/src/test/`, Vitest) | Run in jsdom against an in-memory fake of the API (`fakeApi.ts`). They cover screens, forms, session handling and cache isolation. They do not exercise the real backend |
| CI | The whole backend suite on PostgreSQL 16 and 18.7, and the frontend type check, lint, tests and production build |
| Google Calendar | Tested against fakes of Google's API. A rehearsal against the real API on 2026-12-13, with a spare account and a throwaway calendar, is recorded in DEPLOYMENT.md, section 11 (owner-reported). No automated test calls Google |
| Email | Tested against fakes. Real delivery was checked by hand (owner-reported) |
| Production | Manual smoke tests recorded in DEPLOYMENT.md (owner-reported). No automated test runs against production |

There is no end-to-end test that drives a real browser against a real backend.

## Source map

Where to look for each subject.

| Subject | Files |
|---|---|
| App assembly, middleware order, start-up checks | `backend/app/main.py` |
| Settings and their validation | `backend/app/config.py`, `.env.example`, `render.yaml` |
| Schema | `backend/app/models.py`, `backend/alembic/versions/` |
| Sessions and the route dependencies | `backend/app/auth/sessions.py`, `backend/app/auth/dependencies.py` |
| Sign-in and throttling | `backend/app/api/auth.py`, `backend/app/auth/password_login.py`, `backend/app/auth/throttle.py` |
| Registration | `backend/app/api/registration.py`, `backend/app/auth/registration.py`, `backend/app/mail.py` |
| Booking rules and double-booking prevention | `backend/app/bookings/rules.py`, `backend/app/bookings/service.py`, migration `0008` |
| Schedule | `backend/app/api/availability.py`, `backend/app/bookings/schedule.py` |
| Administrator operations and audit | `backend/app/api/admin.py`, `backend/app/admin.py`, migration `0012` |
| Calendar sync | `backend/app/calendar_sync.py`, `backend/app/google_calendar.py`, migrations `0009` and `0011` |
| CSRF, headers, body limit | `backend/app/origin_check.py`, `backend/app/security_headers.py`, `backend/app/body_limit.py` |
| Serving the web app | `backend/app/frontend.py`, `Dockerfile` |
| Frontend routes and session handling | `frontend/src/App.tsx`, `frontend/src/queryClient.ts`, `frontend/src/auth/sessionCheck.ts`, `frontend/src/components/ProtectedLayout.tsx` |
| Frontend API layer | `frontend/src/api/` |
| Frontend screens | `frontend/src/pages/`, `frontend/src/components/` |
