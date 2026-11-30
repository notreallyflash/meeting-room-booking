# Meeting Room Booking

Internal booking system for the single HQ meeting room.
React (Vite, TypeScript) frontend, FastAPI backend, PostgreSQL database.

**Status:** Phase 2 (booking API) complete. The web interface comes in Phase 3.

## Prerequisites

- Docker Desktop (runs PostgreSQL)
- Python 3.12 or 3.13
- Node.js 20 or newer

## First-time setup

Run from the project root, in PowerShell.

```powershell
# 1. Configuration
Copy-Item .env.example .env
# Then add a random login-throttle key to .env (see Login protection). This prints
# a new value for you to paste in as LOGIN_THROTTLE_HASH_SECRET=...:
py -3.13 -c "import secrets; print(secrets.token_urlsafe(48))"

# 2. Database
docker compose up -d --wait

# 3. Backend
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\alembic.exe upgrade head
cd ..

# 4. Frontend
cd frontend
npm install
cd ..
```

## Running locally

Use two terminals.

```powershell
# Terminal 1: API on http://localhost:8000 (docs at /docs)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-proxy-headers

# Terminal 2: web app on http://localhost:5173
cd frontend
npm run dev
```

The web app forwards `/api` requests to the API, so open http://localhost:5173.

## Test employees

There is no sign-up screen. Test employees are created with a seed script, which is
safe to run repeatedly: employees that already exist are left unchanged.

```powershell
cd backend

# Creates employee1@example.com, employee2@example.com and employee3@example.com.
# You are asked for a password (hidden, entered twice); all three share it.
.\.venv\Scripts\python.exe -m app.seed

# One specific employee
.\.venv\Scripts\python.exe -m app.seed --email "name@example.com" --name "Full Name"

# Set the password again for employees that already exist (also signs them out everywhere)
.\.venv\Scripts\python.exe -m app.seed --reset-password
```

- The password must be at least 12 characters. It is stored only as an Argon2id hash
  and is never printed or logged.
- For unattended use, set the `SEED_EMPLOYEE_PASSWORD` environment variable instead of
  typing the password. Do not put it in `.env` or on the command line.
- Run migrations first (`alembic upgrade head`), or the `employees` table will not exist.

## Authentication

Employees sign in with their work email and password. A successful login starts a
server-side session and sets an `HttpOnly` cookie named `mrb_session`; the browser
sends it automatically on later requests. Logging out deletes the session on the
server, so a copied cookie stops working immediately.

| Method | Path | Purpose | Responses |
|---|---|---|---|
| POST | `/api/v1/auth/login` | Sign in with `{"email", "password"}` | `200` employee, `401` invalid credentials |
| POST | `/api/v1/auth/logout` | End the current session | `204` |
| GET | `/api/v1/auth/me` | The signed-in employee | `200` employee, `401` not signed in |

Try it with curl (ships with Windows) while the API is running:

```powershell
'{"email": "employee1@example.com", "password": "<the password you chose>"}' | Set-Content login.json

curl.exe -c cookies.txt -H "Content-Type: application/json" --data "@login.json" http://127.0.0.1:8000/api/v1/auth/login
curl.exe -b cookies.txt http://127.0.0.1:8000/api/v1/auth/me
curl.exe -b cookies.txt -c cookies.txt -X POST http://127.0.0.1:8000/api/v1/auth/logout

Remove-Item login.json, cookies.txt
```

The interactive API docs at http://localhost:8000/docs work too.

Notes:

- A wrong password, an unknown email and a deactivated employee all get the same
  `401 Invalid email or password`, so the API does not reveal which accounts exist.
- Setting `is_active` to false on an employee ends their access immediately: the database
  deletes their sessions, so setting it back to true later does not revive old logins.
- `--reset-password` in the seed script also deletes the employee's existing sessions.
- Sessions last `SESSION_HOURS` (default 12, maximum 168, one week).
- The cookie is marked `Secure` unless `SESSION_COOKIE_SECURE=false`. Keep it `true`
  anywhere served over HTTPS. For local development over plain http, set it to
  `false` in your `.env`.
- To require a signed-in employee on a new route, add a parameter of type
  `CurrentEmployee` (from `app.auth.dependencies`).
- Cross-site request forgery: every `POST`, `PUT`, `PATCH` and `DELETE` that carries an
  `Origin` header is refused with `403` unless that origin is listed in `CORS_ORIGINS`
  (`Origin: null` is always refused). This check, not CORS, is the protection: CORS only
  stops a foreign page from reading a response. Requests without `Origin` (curl, scripts)
  are allowed, because they cannot carry a browser's session cookie by accident.
  **Same-origin deployments must still list their public origin in `CORS_ORIGINS`**
  (for example `https://rooms.example.com`): browsers send `Origin` on same-origin `POST`
  and `DELETE` requests too, so without it every sign-in and booking is refused.

### Login protection

Failed sign-ins are throttled temporarily, and password checking is capped so that a
flood of login attempts cannot exhaust the server. The defaults below are provisional
technical safeguards, not approved policy; change them in `.env` (restart the API).

| Setting | Default | Meaning |
|---|---|---|
| `LOGIN_RATE_WINDOW_SECONDS` | `900` | Length of a counting window (15 minutes; at most `86400`, one day) |
| `LOGIN_MAX_FAILURES_PER_ACCOUNT` | `10` | Failed attempts per email address per window |
| `LOGIN_MAX_FAILURES_PER_IP` | `50` | Failed attempts per source address per window |
| `LOGIN_HASH_CONCURRENCY` | `4` | Password checks running at once, per API process |
| `LOGIN_HASH_QUEUE` | `32` | Further password checks allowed to wait, per API process |
| `TRUSTED_PROXIES` | empty | Reverse proxies (IPs/CIDRs) whose `X-Forwarded-For` is believed; `0.0.0.0/0` and `::/0` are refused |
| `LOGIN_THROTTLE_HASH_SECRET` | **none; required** | Key for hashing emails and addresses in the throttle table |

- Every attempt is counted for the source address and for the email address tried,
  whether or not that employee exists. Over either limit, login answers `429` with a
  `Retry-After` header and does not check the password, even a correct one. The answer
  is the same for unknown and existing emails.
- A successful login does not count, so colleagues sharing one office address are not
  throttled by each other's sign-ins. Counters reset when their window passes; nothing
  is ever locked permanently.
- Trade-off: someone who knows an employee's email can deliberately use up that
  account's failures and delay that employee's sign-in for up to one window. The
  per-account limit is set fairly high (10) to make accidental throttling unlikely.
- Counters are stored in PostgreSQL (`login_throttles`), so they are shared by every
  API process and instance that uses the same database. Only HMAC-SHA256 values of
  the address and email are stored (keyed with `LOGIN_THROTTLE_HASH_SECRET`). Expired
  counters are deleted during later login requests: each login attempt also removes
  any counters whose window has passed. There is no scheduled cleanup task, so expired
  rows remain until the next login attempt. A refund for a successful login only
  touches the counter window it was charged in, never a newer one.
- The password-check limit is per process: with N worker processes, up to
  N × `LOGIN_HASH_CONCURRENCY` checks can run in total. Beyond the queue, login answers
  `503` with `Retry-After: 1`. Each check uses about 64 MiB, so size this to the host.
- IPv6 clients are counted per /64 block, because one host usually controls a whole /64.

**The throttle key.** `LOGIN_THROTTLE_HASH_SECRET` keys the HMAC that hides emails and
addresses in `login_throttles`, so a copy of the database cannot be used to check guessed
emails offline. There is no default: the API refuses to start without it (migrations
and the seed script do not need it). Use at least 32 random characters, for example from
`secrets.token_urlsafe(48)` as in First-time setup, keep it out of version control like
the rest of `.env`, and never print or log it. Every API process and instance that
shares the database must use the same value, or each would keep its own counters and
the limits would not add up. Changing it (for example after a leak) is safe: existing
counters stop matching, so everyone starts again from zero. The old rows are no longer
used and are deleted by the first login attempt after their window has passed (there
is no scheduled cleanup task). The only effect is that anyone currently throttled is
released early.

**Source address and proxies.** By default the address of the direct connection is used
and `X-Forwarded-For` is ignored, because any client can send that header. Behind a
reverse proxy, list the proxy in `TRUSTED_PROXIES`; the client is then the rightmost
`X-Forwarded-For` entry that is not itself a trusted proxy. Run uvicorn with
`--no-proxy-headers` (as in the commands above): otherwise uvicorn itself rewrites the
client address from that header for connections from `127.0.0.1`, before the
application sees it, and `TRUSTED_PROXIES` would no longer be the only setting that
decides which proxies are believed.

### Adding single sign-on later

The code is split so that Microsoft Entra ID (or another provider) can be added
without changing what already exists:

- `app/auth/sessions.py` and `app/auth/dependencies.py` only know about employees
  and sessions, not about how someone signed in.
- `app/auth/password_login.py` is the one module that knows about passwords.
- `employees.password_hash` is optional, so an employee can exist without a local password.

An SSO login would be a new module that identifies the employee and then calls
`sessions.create_session`, plus a table linking employees to their provider identity.

## Booking API

All booking endpoints require a signed-in employee (the session cookie from login).

| Method | Path | Purpose | Responses |
|---|---|---|---|
| GET | `/api/v1/availability?date=YYYY-MM-DD` | One day's bookings and free/booked intervals | `200`, `422` bad date |
| POST | `/api/v1/bookings` | Book the room | `201`, `409` time taken, `422` invalid |
| GET | `/api/v1/bookings/mine?scope=upcoming\|past` | Your own bookings | `200` |
| GET | `/api/v1/bookings/{id}` | One of your bookings | `200`, `404` |
| DELETE | `/api/v1/bookings/{id}` | Cancel one of your bookings | `200`, `404`, `409` already ended |

### Times

- Send times with a UTC offset, for example `2026-12-06T10:00:00+03:00` or
  `2026-12-06T07:00:00Z`. A time without an offset is refused.
- Times are stored in UTC and returned in the office time zone (`+03:00` for Asia/Kuwait).
- A booking covers `[start_at, end_at)`: it includes its start and excludes its end, so
  one booking can end at 11:00 and the next can start at 11:00.
- The `date` in the availability request is a calendar day in the office time zone.

### Availability

```
GET /api/v1/availability?date=2026-12-06
```

```json
{
  "date": "2026-12-06",
  "timezone": "Asia/Kuwait",
  "room_name": "HQ Meeting Room",
  "slot_minutes": 30,
  "is_working_day": true,
  "window": { "start_at": "2026-12-06T00:00:00+03:00", "end_at": "2026-12-07T00:00:00+03:00" },
  "bookings": [
    { "id": "…", "title": "Team sync", "start_at": "2026-12-06T10:00:00+03:00",
      "end_at": "2026-12-06T11:00:00+03:00", "booked_by": "Test Employee One", "is_mine": true }
  ],
  "intervals": [
    { "start_at": "2026-12-06T00:00:00+03:00", "end_at": "2026-12-06T10:00:00+03:00", "status": "free", "booking_id": null },
    { "start_at": "2026-12-06T10:00:00+03:00", "end_at": "2026-12-06T11:00:00+03:00", "status": "booked", "booking_id": "…" },
    { "start_at": "2026-12-06T11:00:00+03:00", "end_at": "2026-12-07T00:00:00+03:00", "status": "free", "booking_id": null }
  ]
}
```

- `window` is the bookable part of the day: office hours if configured, otherwise the
  whole day. On a non-working day it is `null` and `intervals` is empty.
- `bookings` lists every confirmed booking touching that day with its true start and
  end, including one that began the previous day and runs past midnight.
- `intervals` covers the window with alternating free and booked stretches, clipped to
  the window.
- Other employees see a booking's title, time and the booker's name. They do not see
  the booker's email or the booking's description.

### Create a booking

```powershell
'{"title": "Team sync", "description": "Optional notes", "start_at": "2026-12-06T10:00:00+03:00", "end_at": "2026-12-06T11:00:00+03:00"}' | Set-Content booking.json

curl.exe -b cookies.txt -H "Content-Type: application/json" --data "@booking.json" http://127.0.0.1:8000/api/v1/bookings
```

- `title` is required (1 to 200 characters). `description` is optional (up to 2000).
- The booking always belongs to the signed-in employee. Any other field, such as
  `employee_id`, is refused with `422`.
- `422` with a plain message is returned when the time is invalid: end not after start,
  start in the past, off the slot grid, or outside a configured rule.
- `409` is returned when the time overlaps a confirmed booking.

### My bookings, details and cancelling

```powershell
curl.exe -b cookies.txt "http://127.0.0.1:8000/api/v1/bookings/mine"
curl.exe -b cookies.txt "http://127.0.0.1:8000/api/v1/bookings/mine?scope=past"
curl.exe -b cookies.txt http://127.0.0.1:8000/api/v1/bookings/<booking id>
curl.exe -b cookies.txt -X DELETE http://127.0.0.1:8000/api/v1/bookings/<booking id>
```

- `scope=upcoming` (the default): confirmed bookings that have not ended yet, soonest first.
- `scope=past`: bookings that have ended, plus cancelled ones, most recent first. Each
  shows its `status`. Every booking appears in exactly one of the two lists.
- `limit` (default 100, maximum 200) caps the number returned.
- A booking that does not exist and a booking that belongs to someone else both return
  the same `404`, so nothing is revealed about other people's bookings.
- Cancelling keeps the record and sets `status` to `cancelled`; the time becomes free
  at once. Cancelling an already cancelled booking returns `200` and changes nothing.
  A booking that has already ended cannot be cancelled (`409`).

### How double-booking is prevented

The database itself refuses overlapping confirmed bookings, through this constraint on
the `bookings` table:

```sql
EXCLUDE USING gist (tstzrange(start_at, end_at, '[)') WITH &&) WHERE (status = 'confirmed')
```

It holds even if two people submit the same slot at the same instant, and even for
changes made outside the application. The API also checks for overlaps first so it can
answer with a clear `409`, but the constraint is the guarantee. No PostgreSQL extension
is required: `btree_gist` would only be needed if the constraint also compared a plain
column such as a room id, and there is a single room.

## Tests and checks

```powershell
# Backend (needs the database container running)
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check .

# Frontend
cd frontend
npm test
npm run lint
npm run build
```

Backend tests use the separate `booking_test` database and never touch development data.

## Configuration

All settings live in `.env` (see `.env.example` for the full list).

| Setting | Required | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | PostgreSQL connection used by the API |
| `TEST_DATABASE_URL` | for tests | Database used by the test suite |
| `CORS_ORIGINS` | no | Exact frontend origins allowed to call the API with cookies, comma-separated, as `scheme://host[:port]` (no `*`, `null`, path or trailing slash). Also the only origins allowed to make changes; include the public origin even when the frontend and API share it (see Authentication) |
| `SESSION_HOURS` | no | Hours a login lasts (default 12, maximum 168) |
| `SESSION_COOKIE_SECURE` | no | Send the login cookie over HTTPS only (default `true`) |
| `LOGIN_THROTTLE_HASH_SECRET` | yes, for the API | Random key for the login throttle (see Login protection) |
| `MAX_REQUEST_BODY_BYTES` | no | Largest request body accepted, in bytes (default `65536`, minimum `1024`) |
| `LOGIN_*`, `TRUSTED_PROXIES` | no | Login throttling and proxy trust (see Login protection) |
| `ROOM_NAME` | yes | Display name of the room |
| `OFFICE_TIMEZONE` | yes | IANA time zone, e.g. `Asia/Kuwait` |
| `SLOT_MINUTES` | yes | Slot length; must divide 24 hours evenly |
| `MAX_BOOKING_DURATION_HOURS` | no | Technical maximum length of one booking, in hours (default 8, at most 87,600,000; see below) |
| `OFFICE_OPEN`, `OFFICE_CLOSE` | no | Bookable hours (`HH:MM`); set both or neither |
| `WORKING_DAYS` | no | Bookable weekdays, e.g. `sun,mon,tue,wed,thu` (at least one if set) |
| `MAX_BOOKING_MINUTES` | no | Longest single booking (no more than `MAX_BOOKING_DURATION_HOURS` × 60) |
| `MAX_ADVANCE_DAYS` | no | How far ahead bookings are allowed (at most 36,500) |

The API refuses to start if a value is invalid. Restart it after changing `.env`.

### Request size limit

Every request body is limited to `MAX_REQUEST_BODY_BYTES` (64 KiB by default), checked
before anything parses it. A declared `Content-Length` over the limit is refused at
once without reading the body; otherwise the body is counted as it arrives and refused
as soon as it passes the limit, so a missing or understated `Content-Length` (for
example a chunked upload) cannot get around it. Oversized requests get
`413 {"detail": "Request body is too large."}`, and a malformed `Content-Length` gets
`400 {"detail": "Invalid Content-Length header."}`.

The API only accepts small JSON bodies: the largest legitimate one, a booking with a
2000-character description, is under 13 KiB even if every character is escaped. 64 KiB
leaves a wide margin while keeping the memory any one request can claim small. Raising
it trades more memory per request for headroom; there are no file uploads that would
need more. A reverse proxy in front of the API should also cap body size (for example
nginx `client_max_body_size`), so oversized uploads are stopped even earlier.

### Booking policies awaiting confirmation

The last four settings are company policy, and **none has been confirmed by the
supervisor yet**. The application has no built-in policy: a rule that is unset is not
enforced.

| Rule | While unset | Once set |
|---|---|---|
| Office hours | Any time of day is bookable, including across midnight | A booking must fit within the hours on a single day |
| Working days | Every day is bookable | Every day a booking touches must be a working day |
| Maximum duration | Only the technical `MAX_BOOKING_DURATION_HOURS` limit applies | Longer bookings are refused |
| Advance limit | Any future date is bookable | Start date must be within that many days of today |

Setting a rule later does not alter or remove bookings that already exist. A booking
made outside newly configured office hours still appears in that day's `bookings`.

Three technical rules always apply and are not policy: a booking cannot start in the
past, it must start and end on a `SLOT_MINUTES` boundary, and it cannot be longer than
`MAX_BOOKING_DURATION_HOURS` (default 8). The 8-hour default is a provisional technical
safeguard against one booking holding the room indefinitely, not an approved company
policy; change it through configuration if needed. `MAX_BOOKING_MINUTES` is the
separate policy limit, and when both are set the stricter one applies.

## Database migrations

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head      # apply all migrations
.\.venv\Scripts\alembic.exe current           # show the applied revision
.\.venv\Scripts\alembic.exe downgrade -1      # undo the latest migration

# After changing app/models.py, generate a migration and review it before applying
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
```

| Revision | Creates |
|---|---|
| `0001` | `employees` and `auth_sessions` tables |
| `0002` | `bookings` table with the overlap exclusion constraint (no extension needed) |
| `0003` | Trigger that deletes an employee's sessions when `is_active` changes |
| `0004` | `login_throttles` table for login rate limiting |

## Layout

```
backend/     FastAPI app (app/), Alembic migrations (alembic/), tests (tests/)
frontend/    React app (src/)
docker/      PostgreSQL init script
```
