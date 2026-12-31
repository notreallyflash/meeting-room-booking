# Atrium technical reference

This is the detailed technical reference for developers: the API contracts, authentication
and session behaviour, Google Calendar internals, the Office Administrator API, every
setting, the migrations, and the requirements for hosting Atrium on a server you manage
yourself. For an overview and local setup, start with the [README](../README.md). For
production on Render, Neon and Brevo, see [DEPLOYMENT.md](../DEPLOYMENT.md). For status and
decisions, see the [master roadmap](ATRIUM_MASTER_ROADMAP.md).

Three focused documents sit beside this one: [ARCHITECTURE.md](ARCHITECTURE.md) explains
how the parts work together, [DATA_MODEL.md](DATA_MODEL.md) describes the database schema,
and [API_REFERENCE.md](API_REFERENCE.md) lists every endpoint with its parameters,
responses and errors.

Until 2026-12-14 this material was part of the README. Code comments and start-up error
messages that say "see README, *section*" refer to the sections below, which keep their
original headings.

## Contents

- [Test employees](#test-employees)
- [Authentication](#authentication)
  - [Login protection](#login-protection)
  - [Registration (optional, off by default)](#registration-optional-off-by-default)
  - [Adding single sign-on later](#adding-single-sign-on-later)
- [Booking API](#booking-api)
- [Google Calendar](#google-calendar)
- [Office Administrators](#office-administrators)
- [Tests and checks](#tests-and-checks)
- [Configuration](#configuration)
  - [Request size limit](#request-size-limit)
  - [Booking policies awaiting confirmation](#booking-policies-awaiting-confirmation)
- [Database migrations](#database-migrations)
- [Production deployment checklist](#production-deployment-checklist) (self-managed hosting)

## Test employees

Self-service registration is off by default (see Registration), so there is no sign-up
screen. Create test employees with the seed script instead. It is safe to run
repeatedly: employees that already exist are left unchanged.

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
- The cookie is marked `Secure` unless `SESSION_COOKIE_SECURE=false`. `false` is only
  for local development over plain http: the API refuses to start with it unless
  `CORS_ORIGINS` is set and every entry is an `http://` origin on `localhost`,
  `127.x.x.x` or `[::1]`. Keep it `true` everywhere else.
- To require a signed-in employee on a new route, add a parameter of type
  `CurrentEmployee` (from `app.auth.dependencies`).
- Cross-site request forgery (another website making changes using a signed-in
  employee's cookie): every `POST`, `PUT`, `PATCH` and `DELETE` that carries an
  `Origin` header (the site the request came from) is refused with `403` unless that origin is listed in `CORS_ORIGINS`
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
| `CLIENT_IP_HEADER` | unset | Render only: `cf-connecting-ip` (the only accepted value) takes the client address from that edge header. Cannot be combined with `TRUSTED_PROXIES`; see below |
| `LOGIN_THROTTLE_HASH_SECRET` | **none; required** | Key for hashing emails and addresses in the throttle table |

- Every attempt is counted for the source address and, unless that address is already
  over its limit, for the email address tried, whether or not that employee exists.
  Over either limit, login answers `429` with a `Retry-After` header and does not check
  the password, even a correct one. The answer is the same for unknown and existing
  emails. An attempt refused for its address is not counted against the email, so it
  neither adds a counter for every new address tried nor uses up an employee's limit.
- A successful login does not count, so colleagues sharing one office address are not
  throttled by each other's sign-ins. Counters reset when their window passes; nothing
  is ever locked permanently.
- **Residual limitation (account lockout).** Someone who knows an employee's email can
  deliberately use up that account's allowance: with the defaults, 10 failed attempts
  in a 15-minute window, after which the next sign-in attempt for that email is
  refused, even with the right password. Repeating this in each new window can
  prevent that employee from signing in for as long as it continues, and one source
  address can do it to several employees. Sessions that are already signed in are not
  revoked by it. This comes from password-only sign-in: the account limit is what
  stops passwords being guessed from many addresses, and the server cannot tell the
  employee's own attempt from an attacker's. It is a known limitation, not solved by
  the application. The per-account limit is set fairly high (10) to make accidental
  throttling unlikely.
- When an account first goes over its limit in a window, the API logs one warning
  (logger `app.auth.throttle`). It names the account only by the first 12 characters
  of its HMAC key (never the email or password), the window's start time, and the
  source IP of the request that crossed the limit. That IP is only the triggering
  request's address: earlier failures in the window may have come from other
  addresses, so it does not identify who caused the lockout. In rare cases a login
  refund in the same window causes a second warning with the same key and window.
- Counters are stored in PostgreSQL (`login_throttles`), so they are shared by every
  API process and instance that uses the same database. Only HMAC-SHA256 values (keyed,
  one-way fingerprints) of the address and email are stored, keyed with
  `LOGIN_THROTTLE_HASH_SECRET`.
- There is no scheduled cleanup task. Instead, each login attempt also deletes up to
  100 counters whose window has passed, so no single request does unbounded cleanup
  work; expired rows remain until later attempts remove them.
- A refund for a successful login only touches the counter window it was charged in,
  never a newer one.
- The password-check limit is per process: with N worker processes, up to
  N × `LOGIN_HASH_CONCURRENCY` checks can run in total. Beyond the queue, login answers
  `503` with `Retry-After: 1`. Each check uses about 64 MiB, so size this to the host.
- IPv6 clients are counted per /64 block, because one host usually controls a whole /64.

**The throttle key.** `LOGIN_THROTTLE_HASH_SECRET` keys the HMAC that hides emails and
addresses in `login_throttles`, so a copy of the database cannot be used to check guessed
emails offline. There is no default: the API refuses to start without it (migrations
and the seed script do not need it). Use at least 32 random characters, for example from
`secrets.token_urlsafe(48)` as in the README's Getting started, keep it out of version control like
the rest of `.env`, and never print or log it. Every API process and instance that
shares the database must use the same value, or each would keep its own counters and
the limits would not add up. Changing it (for example after a leak) is safe: existing
counters stop matching, so everyone starts again from zero, and anyone currently
throttled is released early. The old rows are no longer used and are deleted by later
login attempts once their window has passed, as described above.

**Source address and proxies.** By default the address of the direct connection is used
and `X-Forwarded-For` is ignored, because any client can send that header. Behind a
reverse proxy, list the proxy in `TRUSTED_PROXIES`; the client is then the rightmost
`X-Forwarded-For` entry that is not itself a trusted proxy. Run uvicorn with
`--no-proxy-headers` (as in the README's run command): otherwise uvicorn itself rewrites the
client address from that header for connections from `127.0.0.1`, before the
application sees it, and `TRUSTED_PROXIES` would no longer be the only setting that
decides which proxies are believed.

**Client address on Render (`CLIENT_IP_HEADER`, optional, off by default).** Behind
Render, every visitor arrives from Render's internal proxy, so with the defaults they
all share one per-address counter (safe, only coarse). Setting
`CLIENT_IP_HEADER=cf-connecting-ip` makes the API take the client address from the
`CF-Connecting-IP` header that Render's Cloudflare edge sets on every public request.
The header is believed only when the direct connection comes from a private address
(RFC 1918 IPv4 or IPv6 unique-local, as Render's proxy does) and the request carries
it exactly once with one plain IP address; otherwise the direct connection's address
is used, and no other header is ever read. `cf-connecting-ip` is the only accepted
value: `X-Forwarded-For`, `True-Client-IP` and anything else are refused at start-up,
as is combining it with `TRUSTED_PROXIES`.
- It relies on Render's edge always setting the header and on the app being
  reachable only through that edge. That is observed Render behaviour, not a
  documented contract, so verify it on the real service first (DEPLOYMENT.md,
  section 3, with rollback steps).
- Do not use `X-Forwarded-For` for this on Render: clients can add entries, and the
  right-most untrusted entry is a Cloudflare address unless Cloudflare's and Render's
  unpublished proxy ranges were all trusted. Never trust every proxy
  (`FORWARDED_ALLOW_IPS=*`, `0.0.0.0/0`): any client could then choose its address.
- Leave it unset everywhere else (local development, Docker Compose, other hosts).
  Reassess it before changing the Render plan, allowing private-network access to the
  service, or putting another proxy or CDN in front: a private caller that bypasses
  the edge could set the header itself.

### Registration (optional, off by default)

When `REGISTRATION_ENABLED=true`, people can create their own account at `/signup`, but
only by proving they own the email address. No account exists until they do.

1. They enter their full name and work email. The answer is always the same ("If this
   email address can be registered, we have sent a link…"), whether or not the address
   already has an account, so the form cannot be used to find out who is registered.
   The email is sent after that answer, so its timing gives nothing away either.
   - New address: an email with a link to finish, valid for 30 minutes.
   - Address that already has an account (active or deactivated): a short notice that
     an account exists. Nothing about that account changes; registration never
     reactivates a deactivated employee or changes a password.
   - The emails never include the name that was typed in.
2. The link opens `/register/complete`, where they choose a password (at least 12
   characters, as everywhere). That creates an ordinary active employee and sends them to
   Sign in. They are not signed in automatically.

Details:

- The link is a stateless token signed with HMAC-SHA256 (`REGISTRATION_TOKEN_SECRET`): the
  email, the name, its purpose and its expiry. Altered and already-used links are refused
  with one shared message (`400`), which does not say which of the two it was. A genuine
  link whose time has passed gets its own answer (`410`, "This link has expired…"): its
  signature is checked first, and expiry is reported before the account is looked up, so
  the answer never says whether the link was used. "Already used" works because using it
  creates the account, so the email is then taken. Nothing is stored until then, so no
  migration is needed. To invalidate every outstanding link at once, change the secret.
- The token is in the URL fragment (`#…`), which browsers do not send to servers, and the
  page removes it from the address bar as soon as it has read it.
- Requests are rate-limited per source address (`REGISTRATION_MAX_PER_IP`, default 10) and
  per email address (`REGISTRATION_MAX_PER_EMAIL`, default 3) in each
  `LOGIN_RATE_WINDOW_SECONDS` window, counted before the address is looked up. The
  per-email limit also stops the form being used to flood someone's inbox.
- `REGISTRATION_EMAIL_DOMAINS` (optional) limits registration to listed domains. Unset, any
  valid address may register.
- Every new account is an ordinary employee: the API accepts only a name and an email when
  asked, and only the link and a password when finishing. Any other field is refused.
- While registration is off, `/auth/register` and `/auth/register/complete` answer 404 and
  the Sign in page shows no Sign up link.

**Required settings when it is on.** The API will not start without them, and never
prints links instead of sending them.
* Always:
  * `REGISTRATION_TOKEN_SECRET`;
  * `APP_BASE_URL`: the frontend's origin, also listed in `CORS_ORIGINS`, and
    `https://` except on localhost;
  * `MAIL_FROM`.
* With `MAIL_PROVIDER=smtp` (the default): `SMTP_HOST`, `SMTP_USERNAME` and
  `SMTP_PASSWORD`. `SMTP_PORT` defaults to 587. Mail is sent with STARTTLS and a
  verified certificate.
* With `MAIL_PROVIDER=brevo`: `BREVO_API_KEY`. This is Brevo's HTTPS email API, for
  hosts that block SMTP, such as Render Free (DEPLOYMENT.md, section 7). There is no
  fallback from one provider to the other.

**Optional:**
* `REGISTRATION_LINK_MINUTES`: how long a link stays valid. Default 30, at most 1440.
* `MAIL_REPLY_TO`: one address that replies go to, sent as Reply-To by both
  providers.
* `REGISTRATION_EMAIL_DOMAINS`, `REGISTRATION_MAX_PER_EMAIL` and
  `REGISTRATION_MAX_PER_IP` (above).

While `REGISTRATION_ENABLED` is `false` (the default), none of these is used.

**Gmail for a demonstration.** Use a dedicated Gmail account for the project, not a
personal one:

1. In that Google account, turn on 2-Step Verification, then create an **app password**
   (Google Account → Security → App passwords). It is a 16-character code.
2. In `.env`: `REGISTRATION_ENABLED=true`, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`,
   `SMTP_USERNAME=` the Gmail address, `SMTP_PASSWORD=` the app password,
   `MAIL_FROM=Meeting Room Booking <the same Gmail address>`,
   `APP_BASE_URL=http://localhost:5173`, and a new `REGISTRATION_TOKEN_SECRET`. Keep these
   out of version control like the rest of `.env`.
3. Restart the API. Revoke the app password when it is no longer needed.

Notes for a demonstration:
- The link points at `APP_BASE_URL`. With the app on `localhost`, open the email **on the
  computer running the app**; a phone cannot reach `localhost`.
- Send yourself a test registration beforehand. Company mail filters may delay or
  quarantine mail from a Gmail address, and Gmail limits how much one account can send
  per day.
- If an email does not arrive, the API logs `Registration email could not be sent` with
  the error type (never the address).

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

All booking and room endpoints require a signed-in employee (the session cookie from login).

| Method | Path | Purpose | Responses |
|---|---|---|---|
| GET | `/api/v1/rooms` | The active rooms that can be booked, by name | `200` |
| GET | `/api/v1/availability?date=YYYY-MM-DD[&room_id=…]` | One room's bookings and free/booked intervals for one day (the HQ room unless `room_id` is given) | `200`, `404` room unknown or inactive, `422` bad date or room id |
| POST | `/api/v1/bookings` | Book a room (the HQ room unless `room_id` is given) | `201`, `409` time taken or room inactive, `422` invalid |
| GET | `/api/v1/bookings/mine?scope=upcoming\|past` | Your own bookings | `200` |
| GET | `/api/v1/bookings/{id}` | One of your bookings | `200`, `404` |
| DELETE | `/api/v1/bookings/{id}` | Cancel one of your bookings | `200`, `404`, `409` already ended |
| POST | `/api/v1/bookings/{id}/calendar-sync` | Try the Google Calendar step again for one of your bookings (see Google Calendar) | `200`, `404` |

### Rooms

```
GET /api/v1/rooms
```

```json
[
  {
    "id": "00000000-0000-4000-8000-000000000001",
    "name": "Classroom",
    "capacity": null,
    "description": null,
    "amenities": [],
    "is_active": true
  }
]
```

- The list holds the active rooms only. An inactive room is left out, the HQ room
  included; when no room is active, the list is `[]`.
- Each room has exactly these fields: `id`, `name`, `capacity`, `description`,
  `amenities` (amenity codes, `[]` when none) and `is_active` (always `true` here).
- `capacity` is `null` while it is unknown, as the HQ room's is until an admin sets it.
- Rooms are ordered by name, ignoring case (`Alpha`, `beta`, `charlie`), then by id.
- A room's `id` is the `room_id` to give when booking it (Create a booking).
- The endpoint is read-only and takes no parameters. Any other method gets `405`.
  Office Administrators create, edit, deactivate and reactivate rooms through the
  Admin API (Office Administrators, below). A deactivated room disappears from this
  list and refuses new bookings; its existing bookings are kept.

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
  "room_name": "Classroom",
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
- Without `room_id` the schedule covers the HQ room, and its `room_name` is the
  `ROOM_NAME` setting, exactly as before rooms existed.
- With `room_id` it covers that room only, and `room_name` is the room's stored name.
  The room must be active: an unknown or inactive room is `404 {"detail": "Room not
  found."}`, because `GET /api/v1/rooms` lists active rooms only.
- Either way, bookings in other rooms never appear in the schedule.
- `room_id` is a bridge for the multi-room screens. The V2 design draft proposed a
  multi-day, multi-room `GET /api/v1/calendar` to replace this endpoint
  (`docs/V2_SPEC.md`, B.3 and B.8, Slice 3; a historical document). That endpoint has not
  been built: the web app's Day and Week views call this one.

### Create a booking

```powershell
'{"title": "Team sync", "description": "Optional notes", "start_at": "2026-12-06T10:00:00+03:00", "end_at": "2026-12-06T11:00:00+03:00"}' | Set-Content booking.json

curl.exe -b cookies.txt -H "Content-Type: application/json" --data "@booking.json" http://127.0.0.1:8000/api/v1/bookings
```

- `title` is required (1 to 200 characters). `description` is optional (up to 2000).
- `room_id` is optional. Without it, or with `null`, the booking is for the HQ room
  (`00000000-0000-4000-8000-000000000001`, created by migration `0006`), so V1 clients
  keep working unchanged. `GET /api/v1/rooms` lists the rooms that can be booked (see
  Rooms). Office Administrators add rooms (Office Administrators, below); on a
  fresh database the HQ room is the only one.
- `attendee_count` is optional: a whole number from 1 to 500 (`"8"`, `8.0` and `true`
  are refused). When given, it must not exceed the room's capacity. While a room's
  capacity is unknown, as the HQ room's is until an admin sets it, any count is
  refused: leave it out.
- The booking always belongs to the signed-in employee. Any other field, such as
  `employee_id`, is refused with `422`.
- `422` with a plain message is returned when the time is invalid: end not after start,
  start in the past, off the slot grid, or outside a configured rule.
- `422` `Room not found.` is returned for a `room_id` that does not exist.
- `409` `This room is not available for booking.` is returned for a room that is not
  active. It is reported before any overlap.
- `422` is returned when the attendee count does not fit the room:
  `This room holds at most 6 people.` (with the room's capacity), or, while the
  capacity is unknown, `This room's capacity is not set yet, so an attendee count
  cannot be checked. Leave it out.`
- `409` is returned when the time overlaps a confirmed booking in the same room.
  Bookings in other rooms never conflict, and one employee may hold overlapping
  bookings in different rooms.
- The checks run in that order: the request's fields, the time, the room, the attendee
  count, then overlaps.
- Every booking response (create, my bookings, details and cancel) includes `room_id`
  and `attendee_count` (`null` when no count was given, as for every V1 booking).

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

The database itself refuses overlapping confirmed bookings in the same room, through
this constraint on the `bookings` table (migration `0008`):

```sql
EXCLUDE USING gist (room_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) WHERE (status = 'confirmed')
```

It holds even if two people submit the same slot at the same instant, and even for
changes made outside the application. The API also checks for overlaps first so it can
answer with a clear `409`, but the constraint is the guarantee.

Before that check, requests for the same room take turns: each takes a
transaction-scoped advisory lock for its room (`pg_advisory_xact_lock` with a two-part
key derived from the room's id), so requests for different rooms do not wait for each
other. The room's row is read `FOR SHARE` in the same transaction, so a change to the
room, such as a future deactivation, waits until the booking is committed or refused.

Comparing `room_id` with `=` inside a GiST index needs the `btree_gist` extension.
Migration `0005` installs it if it is missing; it is a trusted extension, so a role with
`CREATE` on the database may install it. The API books the HQ room when no `room_id` is
given; for rows written outside the API, `bookings.room_id` defaults to the HQ room too.

## Google Calendar

Optional. When on, each confirmed booking gets a matching event in one shared Google
calendar. It was switched **on in production** on 2026-12-14 (DEPLOYMENT.md, section 11);
whether it is on now requires owner verification.

This is design G1.5: sync state is stored in the database and failed attempts are
retried automatically. The fuller designs G2 and G3 are in `docs/V2_SPEC.md`, B.5.
Three settings (listed under Google Calendar settings) decide whether it runs:

| Settings in `.env` | Result |
|---|---|
| None of the three (the default) | Sync is **off**. Nothing is sent to Google, and booking responses say `"calendar_sync": "disabled"` |
| All three, with a usable client file outside the repository | Sync is **on** |
| Only one or two of them | The API **refuses to start** and names the three settings that must be set together |

A setting with an empty value (`GOOGLE_CALENDAR_ID=`) counts as not set. `render.yaml`
sets none of them.

### What is sent

One central Google account owns one dedicated calendar, "Meeting Room Bookings". Each
confirmed booking has one event in it, holding:

- the booking's title (as the event title) and its room's name (as the location);
- its start and end;
- the booking id, as private metadata. The event id is derived from the booking id.

The booker's name and email and the booking's description are never sent. Events have
no guests, so Google sends no invitations.

### Google Calendar settings

Names only; the values live in the local `.env`, which Git ignores. Never commit them.

| Setting | What it is |
|---|---|
| `GOOGLE_CALENDAR_ID` | The dedicated calendar's ID, from its Google Calendar settings |
| `GOOGLE_OAUTH_CLIENT_FILE` | Path to Google's OAuth client file (type "Desktop app"). Must be **outside** the repository |
| `GOOGLE_OAUTH_REFRESH_TOKEN` | A secret. Written to `.env` by `scripts/google_connect.py` |
| `GOOGLE_CALENDAR_VERIFY_MINUTES` | Optional, default `15`. After a create whose outcome is unknown, how long a cancelled booking's deletion is checked again for an event Google committed late (F3; a heuristic, not a guarantee: Google documents no maximum delay) |
| `GOOGLE_CALENDAR_CHECK_MINUTES` | Optional, default `60`, `0` = never. How often each upcoming synced event is checked for having been deleted by hand (F2) |
| `GOOGLE_CALENDAR_RESTORE_DELETED` | Optional, default `false`. `true` restores an event deleted by hand under its own id; `false` marks the booking's sync failed instead. Tested with mocked Google answers, and seen against Google in the 2026-12-13 rehearsal; rehearse on a throwaway calendar first |

With all three set, the API also refuses to start if the client file is inside the
repository or cannot be used. Its startup log says
`Google Calendar sync: on (state stored; failed attempts retried by the background worker)`
or `... off`.

### Connecting, once

Run this from `backend/` in your own PowerShell window. It needs the development
dependencies, which the README's Getting started installs; the sign-in library is not in the Docker
image.

```powershell
.\.venv\Scripts\python.exe scripts\google_connect.py --account <central account email> --calendar-id <calendar ID>
```

The script opens Google sign-in in the browser and asks for one scope,
`calendar.events.owned` (events on calendars the account owns, nothing else). It then
checks the token and the calendar, and writes the three settings into `.env` in one
atomic step. The script's docstring describes every step and check.

### Booking and cancelling

1. **Create** (`POST /api/v1/bookings`): the booking and a `calendar_sync` row saying
   "this event must exist" are saved in **one transaction**. Then one attempt is made at
   once.
2. **Cancel** (`DELETE /api/v1/bookings/{id}`): the cancellation and "this event must
   go" are saved in one transaction, then one attempt is made. An event that is already
   gone counts as done. Cancelling again asks for the deletion again, which is harmless.

Because the work is committed with the booking, it survives a crash or restart: nothing
depends on the request finishing. The request waits up to 10 seconds for its attempt;
if Google is slower, it answers `"pending"` and the attempt finishes in the background.

Booking responses, `GET /api/v1/bookings/mine` and `GET /api/v1/bookings/{id}` carry
`calendar_sync`:

| Value | Meaning |
|---|---|
| `"synced"` | The calendar matches the booking |
| `"pending"` | Not yet. Retried automatically |
| `"failed"` | Retrying stopped (see below). The booking is saved regardless |
| `"disabled"` | Sync is off |
| `null` (reads only) | Nothing recorded: a booking from before migration 0009, or made while sync was off |

The calendar never blocks or undoes a booking. Every Google request has an 8-second
timeout, and the web app gives up on any API request after 30 seconds.

### Retries and the background worker

Each API process runs one background worker while sync is on. About every 15 seconds it
takes up to 10 due rows and makes one attempt for each.

- **Backoff:** after a failure the row is retried after 30 s, 1, 2, 5, 10, 15 and then
  30 minutes (each ±10%, so processes spread out). After **8 attempts** it stops: the
  row is `"failed"`.
- **Errors retrying cannot fix stop at once** (`"failed"`): the event id belongs to
  another booking, the event was deleted by hand, or Google refuses the request as
  invalid. Network errors, timeouts, 5xx, rate limits and an expired or revoked refresh
  token are retried.
- **Several processes or workers are safe.** Before any attempt, a process takes a
  **lease** on the booking's row in PostgreSQL (an atomic `UPDATE`; workers select rows
  with `FOR UPDATE SKIP LOCKED`). Only the lease holder can record the outcome. No
  in-process lock is involved, so it holds across Uvicorn workers, Render instances and
  restarts.
- **Recovery after a restart or crash needs nothing:** a lease lasts 3 minutes, far
  longer than any attempt (at most four requests of 8 seconds). If its process dies, the
  lease expires and the next worker round takes the row again.
- **A cancellation during a create:** each change of what is wanted raises the row's
  revision. A create that finishes after the booking was cancelled is not recorded as
  done; the deletion follows at once.

The web app shows a note on the booking or cancellation confirmation when the calendar is
pending or failed, a "Google Calendar" line with **Try again** in the booking's details,
and a marker in My Bookings. While sync is off it shows nothing about Google.

### Late events

A create can be sent without an answer coming back (a timeout, a dropped connection, or
the process stopping mid-attempt). Google may then still commit that event later. The
next attempt uses the same event id, so it can never create a second copy; the risk is
only after a cancellation, where a late event could outlive the deletion. So once an
attempt's outcome is unknown, a later deletion is checked again, about 2 minutes after
it and at the end of `GOOGLE_CALENDAR_VERIFY_MINUTES` (default 15), and a late event is
deleted. The booking shows "synced" throughout; only these checks are retried. Google
documents no maximum delay, so this narrows the gap and is **not** a guarantee (F3).
Tested with mocked Google answers only.

### Events deleted by hand

Every minute the worker checks up to 5 upcoming, confirmed, synced events that were not
checked within `GOOGLE_CALENDAR_CHECK_MINUTES` (default 60; `0` turns checks off), one
Google read each. An event deleted in Google Calendar (F2):

- with `GOOGLE_CALENDAR_RESTORE_DELETED=true`, is restored under the same event id;
- with the default `false`, makes the booking's sync **failed** ("Google Calendar not
  updated" in My Bookings, and `degraded` in health), so someone notices;
- if Google no longer knows the id at all, is simply created again.

An event id now holding another booking's event is marked failed, never overwritten. A
cancellation or a manual retry during a check always wins over the check's result.
Restoring is tested with mocked Google answers and was seen against the real API in the
2026-12-13 rehearsal on a throwaway calendar; rehearse it there before turning it on.

### When sync fails

A failure is logged as a warning with the booking id and a short reason, never a token
or the event's content. The same short reason (at most 300 characters) is stored on the
row as `last_error`. To try again now, and restart the attempt count:

```
POST /api/v1/bookings/{id}/calendar-sync
```

- **Owner only:** you must be signed in, and it works only on your own bookings.
  Someone else's booking, or one that does not exist, gets the same `404`. The usual
  Origin check applies.
- **What it does:** brings the event in line with the booking. A confirmed booking gets
  its event (created, or an existing one checked); a cancelled one has its event
  deleted. The booking itself is not changed.
- **Response:** the booking with a new `calendar_sync`. It is safe to repeat. A
  `"failed"` row also goes back to automatic retries.

For operators (local databases only in this version; never public):

- `scripts/calendar_sync_retry.py --all-failed [--limit N] [--apply]` or
  `--booking-id ID ...`: puts **failed** rows back to pending (revision + 1, attempts 0,
  due now; `last_error` kept until the next attempt). Dry run unless `--apply`; at most
  500 rows; rows locked at that moment are skipped and reported. It calls no one: the
  workers pick the rows up at their next poll. It can set no other state.
- `scripts/calendar_sync_status.py`: counts by state, the oldest due work, leases, and
  the last success. Read-only; prints no ids, titles, people or errors.
- `GET /api/v1/health` adds `"calendar_sync": "off" | "ok" | "degraded"`, and the
  worker logs a line of counts every 5 minutes (DEPLOYMENT.md, section 11).

Known limits of this design:

- **Duplicates:** idempotency is best effort; a duplicate event cannot be ruled out
  completely.
- **Events deleted by hand** in Google Calendar are restored only with
  `GOOGLE_CALENDAR_RESTORE_DELETED=true` (mocked tests, and seen against Google in the
  2026-12-13 rehearsal); by default the booking's sync is marked failed (see "Events deleted by hand"
  above).
- **Renaming a room** does not update existing events; each keeps the old location
  until it is retried.

### The refresh token

- **It is a password.** It gives access to the central account's events: keep it only
  in `.env`, and never paste it into logs, tickets or chat.
- **Access tokens are cached in memory** per process until 2 minutes before they
  expire, keyed by a hash (the refresh token itself is not copied). A `401` from Google
  drops the cached token and retries once with a new one.
- **When it expires or is revoked**, sync reports `"failed"`, and the log says to run
  `scripts/google_connect.py` again; run it to issue a new one. If the OAuth consent
  screen is set to the "External" user type with publishing status "Testing", Google
  issues refresh tokens that expire after seven days, so a demo set up more than a week
  ahead may need this. See "Refresh token expiration" in Google's
  [Using OAuth 2.0 to Access Google APIs](https://developers.google.com/identity/protocols/oauth2).
- **To stop sync:** remove the three settings from `.env` and restart the API. To also
  cut Google access, remove the app's access in the central account's Google Account
  security settings.

### Testing

- **Automated tests never reach Google.** The test settings force all three `GOOGLE_*`
  values off, and the Google tests run against a scripted fake of Google's servers.
- **Manual testing changes the real calendar.** With the three settings in `.env`, the
  development API on port 8000 syncs to the real calendar: any booking created or
  cancelled through it creates or deletes a real event. Get explicit approval before
  testing against it, or test on an instance started without the `GOOGLE_*` settings,
  where `calendar_sync` is `"disabled"`.
- **Live testing uses a dedicated test account and calendar only,** on an isolated
  instance, never the development calendar.

### Migration 0009 and production

- **Migration 0009** adds the `calendar_sync` table and changes nothing else. Its
  downgrade refuses while any row is pending or failed, because dropping the table would
  forget events that still need creating or deleting.
- **Neon fingerprints:** `scripts/migrate_neon.py` and its fingerprint describe the 0004
  schema only, and are not used for 0009 or later: `production` was migrated to 0012 by
  the owner with a separately reviewed helper held outside the repository, never by
  running `alembic` by hand against Neon (DEPLOYMENT.md, section 5).
- **In production (switched on 2026-12-14):** the refresh token is in a
  protected Render environment variable, and the OAuth client JSON in a Render Secret
  File (whose path is `GOOGLE_OAUTH_CLIENT_FILE`). The token is not stored in the
  database.

### Migration 0010 (room names)

- Renames rooms **by id, changing only `name`**: `...0001` (the HQ room) becomes
  **Classroom**; where the demo rooms were seeded, `...0002` Boardroom becomes
  **Meeting Room** and `...0003` Collaboration Room becomes **Workspace**. Ids,
  capacities, descriptions, amenities and every booking (cancelled ones included) are
  unchanged; the migration checksums rooms and bookings before and after and aborts
  if anything but a name changed.
- A room missing on a database (the demo rooms exist only where they were seeded) is
  skipped. A room already renamed by an admin to something else is left as it is. It
  refuses, changing nothing, if a new name is already taken by another room, or if
  the HQ room is missing.
- **Not renamed by 0010:** `...0004` Huddle Room. When this migration was written, the
  name Focus Room (quiet work and private calls) needed evidence that the room is
  physically suitable (enclosure, separation from noisy areas), and none was recorded
  in the project.
- Downgrade restores the old names (the 0006 to 0008 downgrade guards compare the HQ
  room with its original name), refusing if an old name was taken meanwhile.
- `scripts/seed_demo_rooms.py` still targets only the local development database
  (127.0.0.1:5433, `booking`) at revision **0008**, where that database stays until its
  owner upgrades it; the pin moves only then. It already inserts the corporate names,
  which 0010 leaves as they are. Its tests use the disposable test database, at head.
- Google Calendar events already created keep the old room name as their location
  until each is retried (see "Known limits" above).
- After 0010, set `ROOM_NAME=Classroom`: it is the HQ room's name for requests that
  name no room.

## Office Administrators

There are two roles: Employee (everyone; registration always creates one) and Office
Administrator. Administrators get an **Admin** tab (`/admin`) with:

- all bookings of all employees, filtered by date, room, status and text;
- cancelling on someone's behalf, with a reason the booker sees ("Cancelled by the
  office");
- creating and editing rooms (name, capacity, description, amenities), and
  deactivating and reactivating them;
- utilisation per room over office hours;
- the audit trail.

Employees never see the tab. Opening `/admin` shows them a notice, and the API answers
them `403` whatever they send.

The admin API is under `/api/v1/admin`. Every endpoint requires an administrator (`401`
when signed out, `403` for an employee), and every change is audited in the same
transaction (it is saved together with its audit record, or not at all):

| Method and path | What it does |
|---|---|
| `GET /rooms` | Every room, active or not, with its upcoming confirmed bookings |
| `POST /rooms` | Create a room (`201`; `409` on a name already used, ignoring case) |
| `PATCH /rooms/{id}` | Change name, capacity, description or amenities (a capacity cannot be removed) |
| `POST /rooms/{id}/deactivate`, `/activate` | Optional `reason`. The HQ room cannot be deactivated |
| `GET /bookings` | All bookings: `from`, `to` (office dates), `room_id`, `employee_id`, `status`, `search`, `limit`, `offset` |
| `POST /bookings/{id}/cancel` | `{"reason": "..."}` (3 to 300 characters). `409` if already cancelled or ended |
| `GET /utilisation?from=&to=` | Per room: bookings, booked and open minutes within office hours, share, average attendees (at most 92 days) |
| `GET /audit` | The audit trail, newest first (`target_type`, `target_id`, `limit`, `offset`) |
| `GET /policies` | The booking rules in force, read-only (they are environment variables) |

`GET /api/v1/auth/me` includes `role` (`employee` or `admin`); the web app uses it only
to decide what to show.

To grant or revoke the role:

- locally, use `scripts/admin_role.py` (dry run unless `--apply`; one account by exact
  email; role and audit row in one transaction);
- on Neon, the owner runs the SQL in DEPLOYMENT.md, section 12.

## Tests and checks

The commands are in the README, under
[Testing and quality checks](../README.md#testing-and-quality-checks).

Backend tests use the separate `booking_test` database and never touch development data.
Because they empty its tables after every test, the run stops before connecting if
`TEST_DATABASE_URL` names a database that does not end in `_test`, or may reach the same
database as `DATABASE_URL` (same server, port and name, whatever the user name or
password). The check compares the host/port combinations each URL actually connects to,
not only the host written after `@`:

- With SQLAlchemy's asyncpg dialect, a non-empty `?host=` query parameter replaces the
  host after `@`. A query host without its own port keeps the port written after `@`.
- Repeated `host=` parameters (`?host=h1:p1&host=h2:p2`) or a comma-separated list
  (`?host=h1,h2&port=p1,p2`) are fallback endpoints; if any of them may be the
  application's database, the run stops.
- An empty `?host=` is discarded when SQLAlchemy parses the URL, so the host after `@`
  applies.
- Every spelling of this machine is one host (`localhost`, `127.x.x.x`, `::1`), and a Unix
  socket directory (`?host=/var/run/postgresql`) counts as this machine.
- A URL with no host at all, which the driver resolves through `PGHOST` or a local socket,
  may be any server. A URL without a port may be any port, not just 5432, because the
  driver may take it from `PGPORT`. Only two different ports written in the URLs count
  as different servers.

The check performs no DNS lookups and no network connections, and reads no environment
variables: the two URLs are only compared as text.

Normal API responses and the error responses the application handles itself carry
`X-Content-Type-Options: nosniff`, `Cache-Control: no-store` and
`Content-Security-Policy: frame-ancestors 'none'`. That includes the documentation
pages, CORS preflight replies, and errors such as 401, 403 (including the Origin
check), 404, 413 (the body limit), 422, 429 and 503.

**Limitation:** a `500 Internal Server Error` caused by an unhandled exception does
**not** get these headers. Starlette's `ServerErrorMiddleware`, which writes that
response, sits outside all of the application's middleware, so the headers middleware
never sees it. If the headers must be on every response, the production reverse proxy
must add them as well (see Production deployment checklist).

## Configuration

All settings live in `.env` (see `.env.example` for the full list).

| Setting | Required | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | PostgreSQL connection used by the API. It must start with `postgresql+asyncpg://`, must not use the libpq parameters `sslmode` or `channel_binding`, and for a database on another machine must end in `?ssl=verify-full`; the API refuses to start otherwise (DEPLOYMENT.md, section 4) |
| `TEST_DATABASE_URL` | for tests | Database used by the test suite |
| `CORS_ORIGINS` | no | Exact frontend origins allowed to call the API with cookies, comma-separated, as `scheme://host[:port]` (no `*`, `null`, path or trailing slash). Also the only origins allowed to make changes; include the public origin even when the frontend and API share it (see Authentication) |
| `SESSION_HOURS` | no | Hours a login lasts (default 12, maximum 168) |
| `SESSION_COOKIE_SECURE` | no | Send the login cookie over HTTPS only (default `true`). `false` is accepted only when every `CORS_ORIGINS` entry is an `http://` loopback origin |
| `LOGIN_THROTTLE_HASH_SECRET` | yes, for the API | Random key for the login throttle (see Login protection) |
| `MAX_REQUEST_BODY_BYTES` | no | Largest request body accepted, in bytes (default `65536`, minimum `1024`) |
| `LOGIN_*`, `TRUSTED_PROXIES`, `CLIENT_IP_HEADER` | no | Login throttling and proxy trust (see Login protection) |
| `ROOM_NAME` | yes | The HQ room's display name: the `room_name` that `GET /api/v1/availability` returns when no `room_id` is given, and part of the API docs title. Every other room's name comes from the database. Keep it equal to the HQ room's stored name (`Classroom` from migration `0010` on); the API does not check that the two match |
| `OFFICE_TIMEZONE` | yes | IANA time zone, e.g. `Asia/Kuwait` |
| `SLOT_MINUTES` | yes | Slot length; must divide 24 hours evenly |
| `MAX_BOOKING_DURATION_HOURS` | no | Technical maximum length of one booking, in hours (default 8, at most 87,600,000; see below) |
| `OFFICE_OPEN`, `OFFICE_CLOSE` | no | Bookable hours (`HH:MM`); set both or neither |
| `WORKING_DAYS` | no | Bookable weekdays, e.g. `sun,mon,tue,wed,thu` (at least one if set) |
| `MAX_BOOKING_MINUTES` | no | Longest single booking (no more than `MAX_BOOKING_DURATION_HOURS` × 60) |
| `MAX_ADVANCE_DAYS` | no | How far ahead bookings are allowed (at most 36,500) |
| `REGISTRATION_ENABLED` | no | Self-service registration (default `false`). When `true`, `REGISTRATION_TOKEN_SECRET`, `APP_BASE_URL`, `MAIL_FROM` and the mail provider's settings are required (see Registration) |
| `REGISTRATION_*`, `MAIL_PROVIDER`, `MAIL_FROM`, `MAIL_REPLY_TO`, `BREVO_API_KEY`, `SMTP_*` | only with registration on | Registration limits and outgoing email (see Registration) |
| `GOOGLE_*` | no | Google Calendar sync, off unless `GOOGLE_CALENDAR_ID`, `GOOGLE_OAUTH_CLIENT_FILE` and `GOOGLE_OAUTH_REFRESH_TOKEN` are all set; setting only some stops the API (see Google Calendar settings) |
| `FRONTEND_DIST_DIR`, `API_DOCS_ENABLED`, `HSTS_SECONDS` | no | Hosting: serve the built web app, API docs on/off, HSTS (DEPLOYMENT.md) |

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

Four rules are company policy, set through `OFFICE_OPEN` and `OFFICE_CLOSE`,
`WORKING_DAYS`, `MAX_BOOKING_MINUTES` and `MAX_ADVANCE_DAYS`, and **none has been
confirmed by the supervisor yet**. The application has no built-in policy: a rule that is
unset is not enforced.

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

Changes to the database structure are made with Alembic migrations: numbered scripts
that upgrade (or downgrade) the schema one revision at a time.

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head      # apply all migrations
.\.venv\Scripts\alembic.exe current           # show the applied revision
.\.venv\Scripts\alembic.exe downgrade -1      # undo the latest migration

# After changing app/models.py, generate a migration and review it before applying
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
```

These commands are for local development and disposable databases on your own machine.
They are not a production procedure: never run `alembic` against Neon (DEPLOYMENT.md,
section 5; roadmap, section 16, rule 6).

| Revision | Creates |
|---|---|
| `0001` | `employees` and `auth_sessions` tables |
| `0002` | `bookings` table with a global overlap exclusion constraint (replaced by `0008`) |
| `0003` | Trigger that deletes an employee's sessions when `is_active` changes |
| `0004` | `login_throttles` table for login rate limiting |
| `0005` | The `btree_gist` extension, only if missing (its downgrade removes it only if `0005` installed it) |
| `0006` | `rooms` table, with the HQ room every V1 booking belongs to (capacity unknown until an admin sets it) |
| `0007` | `bookings.room_id` (default: the HQ room) and `bookings.attendee_count` (NULL when unknown) |
| `0008` | Overlap constraint scoped to one room, replacing the global one |
| `0009` | `calendar_sync` table: where each booking's Google Calendar event stands |
| `0010` | Corporate room names, by fixed id: HQ room to Classroom, and (where seeded) Boardroom to Meeting Room, Collaboration Room to Workspace |
| `0011` | `calendar_sync.verify_absent_until`: after a create whose outcome is unknown, the window in which a cancelled booking's deletion is checked again for a late event (F3) |
| `0012` | Office Administrator role (`employees.role`), administrator cancellations (`bookings.cancelled_by`, `cancel_reason`) and the append-only `admin_audit` table. **The head.** |

The downgrade of `0011` refuses while a verification window is open; that of `0012`
refuses while there is an administrator, an administrator cancellation or an audit row.

The downgrades of `0006` to `0008` refuse, changing nothing, when they would lose data
(another room, a booking in it, a recorded attendee count, or an edited HQ room).

## Production deployment checklist

> **These are requirements for running the API on a server you manage yourself.**
> Production (Render, Neon and Brevo, built from this repository's `Dockerfile` and
> `render.yaml`) follows **DEPLOYMENT.md** instead, which takes precedence for it: its
> order of operations is in section 9, and its proxy settings (`--proxy-headers` with no
> trusted remote proxy) are in section 3. On any other host, configure and check each
> item below in that environment.

### Settings

- `SESSION_COOKIE_SECURE=true` (the default). The API refuses to start with `false`
  unless every `CORS_ORIGINS` entry is an `http://` loopback origin, so a copied
  development `.env` fails loudly instead of sending the cookie over plain http.
- `CORS_ORIGINS` lists the public frontend origin, even when the frontend and API share
  it (see Authentication: the Origin check refuses changes from unlisted origins).
- `LOGIN_THROTTLE_HASH_SECRET` is a fresh random value from your secret store, shared
  by every API process.
- `DATABASE_URL` uses the restricted application role (below), never the owner.
- `TEST_DATABASE_URL` is not set on production servers, and the tests are never run there.
- Do not copy the credentials from `.env.example`; they are for the local container only.
- `/docs`, `/redoc` and `/openapi.json` are public (schema only) while
  `API_DOCS_ENABLED` is `true`, its default. Set `API_DOCS_ENABLED=false` if they should
  not be reachable: the three paths then do not exist. Blocking them at the proxy works
  too.

### 1. Database roles and privileges

> **Outdated: do not run the SQL below.** This section was written for the first version
> of the schema. It does not cover the tables and columns added since (rooms, Google
> Calendar sync, registration, the Office Administrator role and the audit trail), so an
> API started with these grants fails. A corrected procedure waits for the database-role
> decision D10 in `docs/ATRIUM_MASTER_ROADMAP.md` (see also S9 there). Until then, do not
> set up a separate restricted role from this section. The text is kept as the record of
> the original design.

Use two roles:

- **Migration owner**: owns the tables, runs `alembic upgrade head`, and is used for
  administration (creating employees with the seed script, deactivating employees).
- **Application role**: used only by the running API. It must not be a superuser, must
  not own any table or the database, and must not be able to create roles or databases.

Run migrations with the owner, for example by setting `DATABASE_URL` to the owner's URL
for that command only (an environment variable overrides `.env`), and start the API
with the application role's URL.

The minimum privileges, worked out from the application's queries (`app/auth`,
`app/bookings/service.py`):

| Table | Application role needs | Used for |
|---|---|---|
| `employees` | `SELECT`; `UPDATE (password_hash, updated_at)` | Sign-in lookup and session checks; the row lock taken at sign-in (`SELECT ... FOR UPDATE` needs `UPDATE` on a column); upgrading an old password hash at sign-in |
| `auth_sessions` | `SELECT, INSERT, DELETE` | Session checks, sign-in, sign-out and removing expired sessions |
| `bookings` | `SELECT, INSERT`; `UPDATE (status, updated_at)` | Schedule and own bookings, creating, cancelling (bookings are never deleted) |
| `login_throttles` | `SELECT, INSERT, UPDATE, DELETE` | Login rate limiting (an upsert, refunds, and removing expired counters) |

Nothing else is needed: no `TRUNCATE`, `REFERENCES`, `TRIGGER` or `CREATE`, and no
access to `alembic_version`. `gen_random_uuid()` and `pg_advisory_xact_lock()` are
available to every role by default, and foreign-key checks run with the owner's rights.
The application never changes `is_active` or creates employees, so the session-revoking
trigger (`0003`) only ever runs for the owner. An illustrative setup, with placeholder
names and the password taken from your secret store (outdated, see the note above; do not
run it):

```sql
CREATE ROLE booking_app LOGIN PASSWORD '<from your secret store>'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE booking TO booking_app;
GRANT USAGE ON SCHEMA public TO booking_app;
GRANT SELECT, UPDATE (password_hash, updated_at) ON employees TO booking_app;
GRANT SELECT, INSERT, DELETE ON auth_sessions TO booking_app;
GRANT SELECT, INSERT, UPDATE (status, updated_at) ON bookings TO booking_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON login_throttles TO booking_app;
```

Check it before relying on it: run the API with this role and exercise sign-in, sign-out,
booking, cancelling and a throttled login. A migration that adds a table must also add its
grants. (The test suite empties tables with `TRUNCATE`, so it runs as the owner of the
separate test database, never against production.)

### 2. Running the API (uvicorn) behind a reverse proxy

- Never use `--reload` in production.
- Always pass `--no-proxy-headers`. The API reads `X-Forwarded-For` itself, only from
  `TRUSTED_PROXIES` (see Login protection); without the flag uvicorn would also rewrite
  the client address on its own.
- Never publish the API port to the internet. Only the reverse proxy is public.
- **Proxy on the same host**: bind to loopback and trust only the proxy's loopback address:

  ```
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --workers 2
  TRUSTED_PROXIES=127.0.0.1
  ```

- **Proxy in a private container network**: bind to all interfaces inside the API
  container (`--host 0.0.0.0`), do not publish its port (no `ports:` entry), and set
  `TRUSTED_PROXIES` to the proxy container's fixed address only, not the whole network.
- `TRUSTED_PROXIES` must list only proxies you operate. The proxy must append the real
  client address to `X-Forwarded-For` (for example nginx
  `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`).
- Each worker runs its own Argon2 gate (`LOGIN_HASH_CONCURRENCY`, about 64 MiB per running
  hash), so size `--workers` with memory in mind.
- Cap request bodies at the proxy as well (see Request size limit).

### 3. HTTPS and HSTS

HSTS (HTTP Strict Transport Security) is a response header that tells browsers to use
only HTTPS for the site from then on.

- TLS terminates at the reverse proxy. Redirect every `http://` request to `https://` there.
- Add `Strict-Transport-Security` at the proxy only after HTTPS is confirmed working for the
  site, starting with a short `max-age` (for example `300`) and raising it to a year
  (`31536000`) once stable.
- Do not add `includeSubDomains` unless every subdomain of the domain serves HTTPS, and do
  not use `preload` without that review.
- By default the API itself sets no HSTS header (`HSTS_SECONDS=0`); it does not know how
  it is reached. Where the proxy cannot be configured to add it, `HSTS_SECONDS` greater
  than `0` makes the API send `Strict-Transport-Security: max-age=<that value>` on its own
  responses, with no `includeSubDomains` or `preload`. Use it only for a site served
  exclusively over HTTPS.

### 4. Security headers on the frontend server

The API already sends `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` and
`Content-Security-Policy: frame-ancestors 'none'` on its normal and handled error
responses, but not on a 500 caused by an unhandled exception (see Tests and checks).
To cover every API response, have the reverse proxy add those three headers to the
API's responses too (for nginx, `add_header ... always;` so they also apply to error
status codes).

**When the API serves the built frontend itself** (`FRONTEND_DIST_DIR` set, as in the
`Dockerfile`), it adds these headers to every web-app response on its own
(`app/frontend.py`), and the table below is not needed:

| Header | Value the API sends |
|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `same-origin` |
| `Cross-Origin-Opener-Policy` | `same-origin` |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=()` |
| `X-Content-Type-Options` | `nosniff` (from the API's security-headers middleware) |
| `Cache-Control` | `public, max-age=31536000, immutable` for files in `/assets`; `no-cache` for `index.html` and everything else |

**When a separate server delivers the built frontend** (`npm run build`, then the files in
`frontend/dist`), that server must add its own headers. The table below is the
recommendation written for that case. It differs from what the API sends in a few values
(`img-src` without `data:`, `base-uri 'self'`, the `Referrer-Policy` value, `usb=()`, and
no `Cross-Origin-Opener-Policy`); the two lists have not been reconciled, so check the
built app against whichever policy you send, as described below the table. The Content
Security Policy (CSP) tells the browser which sources the page may load scripts, styles
and other content from:

| Header | Value |
|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'` |
| `X-Frame-Options` | `DENY` (frame protection for older browsers, and while the CSP is only reported) |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=(), usb=()` |

- The policy assumes the API is served from the same origin under `/api/v1`. If it is
  on another origin, add that origin to `connect-src`.
- **Roll the CSP out as `Content-Security-Policy-Report-Only` first**, use every page of the
  built app (sign-in, schedule, booking, my bookings, cancelling, sign-out), check the
  browser console for violations, and only then send it as `Content-Security-Policy`.
- Do not put a CSP on the Vite development server: development reloading injects inline
  styles and scripts that a strict policy would block.

### 5. Backups and recovery

- Schedule PostgreSQL backups (for example a nightly `pg_dump --format=custom`, or the
  hosting provider's snapshots with point-in-time recovery), stored off the database
  host, encrypted, with a defined retention period, and alert when a backup fails.
- Backups contain employee emails, password hashes and session hashes: protect them like
  the database itself.
- Test a restore regularly into a separate, empty database: restore, run
  `alembic current`, and check that employees and bookings are present.
- After restoring production from a backup, empty `auth_sessions` and `login_throttles`.
  Otherwise sessions that were signed out or revoked after the backup was taken would
  work again; everyone simply signs in again.
