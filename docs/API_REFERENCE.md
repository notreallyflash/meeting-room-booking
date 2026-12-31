# Atrium API reference

This is the endpoint-by-endpoint reference for the HTTP API that Atrium's backend
implements. The inventory was built from the routers registered in
`backend/app/main.py` and the handlers in `backend/app/api/`, not from earlier plans.
Where behaviour is not obvious from a handler, the tests in `backend/tests/` were used to
confirm it.

It describes the code, not a deployment. Whether a particular server has registration or
Google Calendar sync switched on depends on its configuration.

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
> In this document they are the `calendar_sync` query parameter of [GET `/admin/bookings`](#get-adminbookings) and the meaning of `"degraded"` under the health endpoint. On the deployed branch that parameter does not exist, and `"degraded"` also follows any failed sync however old, and not a refusal of the credentials. Everything else in this document describes the deployed
> branch as well. The pull request that added this text changed documentation only: it
> neither integrates nor deploys that code. **Remove or revise this note in the same
> change that integrates the feature branch.**

Related documents: [ARCHITECTURE.md](ARCHITECTURE.md) explains how the pieces fit
together, [DATA_MODEL.md](DATA_MODEL.md) describes the tables behind these endpoints, and
[REFERENCE.md](REFERENCE.md) has the configuration settings, `curl` walkthroughs and the
operational detail of sign-in protection and Google Calendar sync.

All names, emails and identifiers in the examples are fictional.

## Contents

- [Endpoint summary](#endpoint-summary)
- [Conventions](#conventions)
- [Security behaviour](#security-behaviour)
- [Health](#health)
- [Authentication and sessions](#authentication-and-sessions)
- [Registration](#registration)
- [Rooms and availability](#rooms-and-availability)
- [Bookings](#bookings)
- [Administration](#administration)
- [Not implemented](#not-implemented)
- [Inconsistencies and unverified behaviour](#inconsistencies-and-unverified-behaviour)

## Endpoint summary

Every path is under `/api/v1`. "Employee" means any signed-in, active account;
"Administrator" means one whose role is `admin`.

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/health/live` | Public | Liveness; no database work |
| GET | `/health` | Public | Database reachability and calendar sync status |
| POST | `/auth/login` | Public | Sign in |
| POST | `/auth/logout` | Public | End the session |
| GET | `/auth/me` | Employee | The signed-in employee |
| GET | `/auth/registration` | Public | Whether self-registration is on |
| POST | `/auth/register` | Public, only while registration is on | Ask for a registration link |
| POST | `/auth/register/complete` | Public, only while registration is on | Create the account from a link |
| GET | `/rooms` | Employee | Active rooms |
| GET | `/availability` | Employee | One room's schedule for one day |
| POST | `/bookings` | Employee | Create a booking |
| GET | `/bookings/mine` | Employee | Your own bookings |
| GET | `/bookings/{booking_id}` | Employee, own booking | One of your bookings |
| DELETE | `/bookings/{booking_id}` | Employee, own booking | Cancel one of your bookings |
| POST | `/bookings/{booking_id}/calendar-sync` | Employee, own booking | Retry the booking's Google Calendar step |
| GET | `/admin/rooms` | Administrator | Every room, active or not |
| POST | `/admin/rooms` | Administrator | Create a room |
| PATCH | `/admin/rooms/{room_id}` | Administrator | Edit a room |
| POST | `/admin/rooms/{room_id}/deactivate` | Administrator | Stop new bookings in a room |
| POST | `/admin/rooms/{room_id}/activate` | Administrator | Allow bookings in a room again |
| GET | `/admin/bookings` | Administrator | Bookings of every employee |
| POST | `/admin/bookings/{booking_id}/cancel` | Administrator | Cancel a booking on the booker's behalf |
| GET | `/admin/utilisation` | Administrator | Room usage over a period |
| GET | `/admin/audit` | Administrator | The audit trail |
| GET | `/admin/policies` | Administrator | The booking rules in force |

That is the whole API: 25 operations. There are no endpoints to edit or reschedule a
booking, to reset a password, or to list, create, deactivate or change employees. See
[Not implemented](#not-implemented).

When `API_DOCS_ENABLED` is true (the default, for development), FastAPI also serves
`/docs`, `/redoc` and `/openapi.json` at the root, outside `/api/v1`. The hosted
configuration in `render.yaml` sets it to false, and those three paths then do not exist.

## Conventions

**Format.** Requests and responses are JSON. Send `Content-Type: application/json` with a
body.

**Identifiers** are UUIDs. A path or query value that is not a UUID is answered `422`.

**Times.** Send instants with a UTC offset, for example `2026-12-06T10:00:00+03:00` or
`2026-12-06T07:00:00Z`. A time without an offset is refused. The server stores UTC and
answers in the office time zone (`OFFICE_TIMEZONE`) with its offset. Dates in query
parameters (`date`, `from`, `to`) are calendar days in the office time zone, written
`YYYY-MM-DD`.

**Errors** have one of two shapes:

```json
{ "detail": "The room is already booked for some or all of that time." }
```

```json
{ "detail": [ { "type": "missing", "loc": ["body", "title"], "msg": "Field required" } ] }
```

The first is used for every error the application raises itself, including some `422`
answers. The second is FastAPI's field validation, always `422`: a list with one object
per problem, each with at least `type`, `loc` and `msg`. A client must accept both shapes
for `422`.

**Status codes used across the API:**

| Code | Meaning here |
|---|---|
| `400` | A malformed `Content-Length` header; an invalid or used registration link |
| `401` | No valid session. `{"detail": "Not authenticated"}`, or `Invalid email or password` from sign-in |
| `403` | A cross-origin state-changing request, or an employee calling an administrator endpoint |
| `404` | Unknown path; a record that does not exist or is not yours; registration endpoints while registration is off |
| `405` | A method the path does not support |
| `409` | The request conflicts with current data: a time already booked, an inactive room, a booking that has ended |
| `410` | A genuine registration link whose time has passed |
| `413` | Request body larger than `MAX_REQUEST_BODY_BYTES` (default 64 KiB) |
| `422` | Invalid input |
| `429` | Too many sign-in or registration attempts; carries `Retry-After` in seconds |
| `503` | Too many password checks in progress; carries `Retry-After: 1` |

An unhandled server error is answered `500` by the framework with a plain-text body, not
JSON.

**Pagination.** Only two endpoints page: `GET /admin/bookings` and `GET /admin/audit`
take `limit` and `offset`. `GET /bookings/mine` takes `limit` only. Nothing else pages.

**`calendar_sync` values.** Booking responses carry where the booking's Google Calendar
event stands:

| Value | Meaning |
|---|---|
| `"synced"` | Google matches the booking |
| `"pending"` | Not yet; the server retries by itself |
| `"failed"` | Retrying stopped; a manual retry starts again |
| `"disabled"` | Google Calendar sync is off on this server |
| `null` | Sync is on but nothing is recorded for this booking (made before sync was on) |

The booking itself is saved in every case: it is committed before Google is called, so
Google can neither prevent nor undo it. A create, cancel or retry request may then wait up
to 10 seconds for one immediate attempt before it answers.

## Security behaviour

**Session cookie.** Signing in sets a cookie named `mrb_session`:

```
Set-Cookie: mrb_session=<random token>; HttpOnly; Max-Age=43200; Path=/; SameSite=lax; Secure
```

- `HttpOnly`: page scripts cannot read it. The web app never sees the token.
- `Secure` unless `SESSION_COOKIE_SECURE=false`, which the server accepts only when every
  configured origin is plain `http` on this machine.
- `SameSite=lax`: browsers do not send it on cross-site `POST` requests.
- `Max-Age` equals `SESSION_HOURS` (default 12, maximum 168).

The server stores only a SHA-256 hash of the token. There is no bearer token, API key or
other way to authenticate.

**Session expiry.** A session lasts `SESSION_HOURS` from sign-in and is not extended by
use. It also ends when the employee signs out, when the account is deactivated or
reactivated, and when its password is reset with the seed script. After any of these the
next request is answered `401`.

**Cross-site request forgery.** Every `POST`, `PUT`, `PATCH` and `DELETE` that carries an
`Origin` header is refused with `403 {"detail": "Cross-origin request refused."}` unless
the origin is exactly one of `CORS_ORIGINS`. `Origin: null` is always refused. The check
runs before routing, authentication and body parsing. A request without an `Origin`
header is let through, because a browser always sends one on these methods and a
non-browser client cannot carry a browser's session by accident. `GET`, `HEAD` and
`OPTIONS` are never blocked. There is no CSRF token.

A same-origin deployment must still list its own public origin in `CORS_ORIGINS`:
browsers send `Origin` on same-origin `POST` and `DELETE` requests too.

**CORS.** Credentialed requests are allowed from the exact origins in `CORS_ORIGINS`
only. A wildcard is refused at start-up.

**Authorisation.** Three levels, all checked on the server for every request:

- *Employee*: a valid session whose account is active. Otherwise `401`.
- *Own booking*: the booking's `employee_id` is the signed-in employee. A booking that
  belongs to someone else is answered exactly like one that does not exist: `404`.
- *Administrator*: the account's role, read from the database on each request, is
  `admin`. A signed-out caller gets `401`; a signed-in employee gets
  `403 {"detail": "Office Administrators only"}`.

No request can set a role, an owner or a status: request models refuse unknown fields
where that matters, and the booker is always taken from the session.

**Throttling.** Only sign-in and registration requests are rate limited (see those
endpoints). No other endpoint has a rate limit.

**Request size.** A body larger than `MAX_REQUEST_BODY_BYTES` is refused with `413`,
whether or not `Content-Length` declared it.

**Response headers.** Every response that passes through the application's middleware
carries `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` and
`Content-Security-Policy: frame-ancestors 'none'`, and `Strict-Transport-Security` when
`HSTS_SECONDS` is above zero. That includes handlers' answers, validation errors and the
middleware's own refusals (`403`, `413`, `400`). The exception is an unhandled server
error: that `500` is generated by the framework's error handler, which sits outside the
application's middleware, and carries none of these headers.

## Health

### GET `/health/live`

Liveness. Does no database work, so a hosting platform's frequent checks do not wake a
database that sleeps when idle.

- **Access:** public.
- **Response `200`:** `{"status": "ok"}`

### GET `/health`

Whether PostgreSQL can be reached, and one word on Google Calendar sync.

- **Access:** public.
- **Response `200`:**

```json
{ "status": "ok", "database": "ok", "calendar_sync": "off" }
```

| Field | Values |
|---|---|
| `status` | Always `"ok"` |
| `database` | `"ok"`, or `"unavailable"` if `SELECT 1` fails or takes more than 2 seconds |
| `calendar_sync` | `"off"` (sync not configured), `"ok"` or `"degraded"` |

The status code is `200` even when the database is unavailable: read the body. The
`calendar_sync` word comes from what the background worker last measured in the answering
process; the request itself does no sync work. `"degraded"` means the worker is not
running or has stalled, its last round or count failed, Google refused the stored
credentials and no sync has succeeded since, the sync of a booking that has
not ended yet has failed for good, or due work has waited more than 15 minutes. Nothing more is exposed here: no
counts, ids or error text.

## Authentication and sessions

### POST `/auth/login`

Sign in with a work email and password.

- **Access:** public.
- **Body:**

| Field | Type | Rules |
|---|---|---|
| `email` | string | 3 to 320 characters. Compared after trimming and lowercasing |
| `password` | string | 1 to 1024 characters |

- **Response `200`:** the employee, and the session cookie.

```json
{
  "id": "5b0f6c1e-2a4d-4c8b-9f3a-7d1e2c3b4a59",
  "full_name": "Layla Hassan",
  "email": "layla.hassan@example.com",
  "role": "employee"
}
```

- **Errors:**

| Code | When |
|---|---|
| `401` | `Invalid email or password`. The same answer for an unknown email, a wrong password, a deactivated account and an account without a password |
| `422` | A field is missing or out of range |
| `429` | Too many failed attempts from this address or for this email. `Retry-After` gives the seconds left in the window |
| `503` | Too many password checks are running in this process. `Retry-After: 1` |

- **Throttling.** Failed attempts are counted per source address
  (`LOGIN_MAX_FAILURES_PER_IP`, default 50) and per email tried
  (`LOGIN_MAX_FAILURES_PER_ACCOUNT`, default 10) in a fixed window
  (`LOGIN_RATE_WINDOW_SECONDS`, default 900). A successful sign-in gives its attempt
  back, so only failures count. The email is counted whether or not an account exists, so
  a `429` reveals nothing. Nothing is locked permanently.
- **Side effects:** writes the throttle counters; on success creates an `auth_sessions`
  row and deletes sessions that have expired, for any employee.

### POST `/auth/logout`

End the current session and clear the cookie.

- **Access:** public. Safe to call when signed out.
- **Body:** none.
- **Response `204`:** no content. The session row, if the cookie named one, is deleted.

### GET `/auth/me`

The signed-in employee. The web app calls this to restore a session after a page reload.

- **Access:** employee.
- **Response `200`:** the same object as sign-in returns.
- **Errors:** `401` when there is no valid session.

`role` tells the web app what to show. The server does not rely on the client for it.

## Registration

Self-registration is off unless `REGISTRATION_ENABLED=true`. While it is off, the two
`POST` endpoints answer `404 {"detail": "Not Found"}`.

### GET `/auth/registration`

Whether the sign-up page should be offered.

- **Access:** public.
- **Response `200`:** `{"enabled": false}`

### POST `/auth/register`

Ask for an account. No account is created yet: a link is emailed to the address.

- **Access:** public, while registration is on.
- **Body** (unknown fields are refused):

| Field | Type | Rules |
|---|---|---|
| `full_name` | string | 1 to 200 characters after surrounding and repeated spaces are removed; no control characters |
| `email` | string | A plain ASCII address, at most 254 characters, with a domain name. Lowercased. If `REGISTRATION_EMAIL_DOMAINS` is set, the domain must be one of them |

- **Response `202`:** always the same message, whether or not the address already has an
  account.

```json
{ "detail": "If this email address can be registered, we have sent a link to it to finish creating the account. Check your inbox; the link expires soon." }
```

- **Errors:**

| Code | When |
|---|---|
| `404` | Registration is off |
| `422` | Invalid name or address, or `Use an email address at <domains>.` when the domain is not allowed |
| `429` | Too many requests from this address (`REGISTRATION_MAX_PER_IP`, default 10) or for this email (`REGISTRATION_MAX_PER_EMAIL`, default 3) in the same window as sign-in. `Retry-After` is set |

- **Side effects:** writes the rate-limit counters for the source address and for the
  email to `login_throttles`, as keyed hashes; they are never refunded. After the
  response is sent, one email goes to the address: a link to finish if it has no
  account, or a short notice if it has. No pending-registration record and no token row
  is stored, and no `employees` row is written: the account is created only when a
  valid link is completed (next endpoint). A failure to send is logged and not reported
  to the caller, and nothing is retried.

The link is `<APP_BASE_URL>/register/complete#<token>`. The token is in the URL
fragment, which browsers do not send to servers. It is signed, carries the name, the
address and an expiry, and is valid for `REGISTRATION_LINK_MINUTES` (default 30).

### POST `/auth/register/complete`

Create the account from the emailed link. This does not sign in.

- **Access:** public, while registration is on.
- **Body** (unknown fields are refused):

| Field | Type | Rules |
|---|---|---|
| `token` | string | The part of the link after `#`. 1 to 2048 characters |
| `password` | string | 12 to 1024 characters |

- **Response `201`:** `{"detail": "Your account is ready. You can now sign in."}`
- **Errors:**

| Code | When |
|---|---|
| `400` | The link is malformed, altered or already used, or the address has an account |
| `404` | Registration is off |
| `410` | The link is genuine and its time has passed |
| `422` | A field is missing or out of range |
| `503` | The server is busy hashing passwords. `Retry-After: 1` |

- **Side effects:** inserts one `employees` row with the name and address from the link,
  the password's Argon2id hash, role `employee` and active. Using the link makes it
  single-use: the address is then taken.

## Rooms and availability

### GET `/rooms`

The rooms that can be booked.

- **Access:** employee.
- **Parameters:** none.
- **Response `200`:** active rooms only, ordered by name ignoring case, then by id.

```json
[
  {
    "id": "00000000-0000-4000-8000-000000000001",
    "name": "Classroom",
    "capacity": null,
    "description": null,
    "amenities": [],
    "is_active": true
  },
  {
    "id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
    "name": "Meeting Room",
    "capacity": 10,
    "description": "Second floor",
    "amenities": ["display", "whiteboard"],
    "is_active": true
  }
]
```

`capacity` is `null` while it is unknown, which is possible only for the HQ room (the
first one above, with its fixed id) until an administrator sets it. Amenity codes are
`display`, `video_conferencing`, `whiteboard`, `speakerphone` and `wheelchair_access`.
The list is `[]` when no room is active.

### GET `/availability`

One room's confirmed bookings and its free and booked intervals for one day.

- **Access:** employee.
- **Query parameters:**

| Name | Type | Required | Rules |
|---|---|---|---|
| `date` | date | yes | From 2000-01-01 to 2100-12-31 |
| `room_id` | UUID | no | An active room. Omitted: the HQ room |

- **Response `200`:**

```json
{
  "date": "2026-12-06",
  "timezone": "Asia/Kuwait",
  "room_name": "Meeting Room",
  "slot_minutes": 30,
  "is_working_day": true,
  "window": { "start_at": "2026-12-06T08:00:00+03:00", "end_at": "2026-12-06T18:00:00+03:00" },
  "bookings": [
    {
      "id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60",
      "title": "Team sync",
      "start_at": "2026-12-06T10:00:00+03:00",
      "end_at": "2026-12-06T11:00:00+03:00",
      "booked_by": "Layla Hassan",
      "is_mine": true
    }
  ],
  "intervals": [
    { "start_at": "2026-12-06T08:00:00+03:00", "end_at": "2026-12-06T10:00:00+03:00", "status": "free", "booking_id": null },
    { "start_at": "2026-12-06T10:00:00+03:00", "end_at": "2026-12-06T11:00:00+03:00", "status": "booked", "booking_id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60" },
    { "start_at": "2026-12-06T11:00:00+03:00", "end_at": "2026-12-06T18:00:00+03:00", "status": "free", "booking_id": null }
  ]
}
```

| Field | Meaning |
|---|---|
| `window` | The bookable part of the day: office hours if `OFFICE_OPEN` and `OFFICE_CLOSE` are set, otherwise the whole day. `null` on a non-working day |
| `bookings` | Every confirmed booking in the room that touches the day, with its true start and end, including one that started the day before |
| `intervals` | The window split into alternating free and booked stretches, clipped to the window. Empty on a non-working day |
| `is_mine` | Whether the signed-in employee made the booking |

Other employees see a booking's title, time and the booker's name. The booker's email and
the booking's description are never returned here. Cancelled bookings do not appear.

- **Errors:**

| Code | When |
|---|---|
| `404` | `Room not found.` for a `room_id` that does not exist or is inactive |
| `422` | Missing or malformed `date`, a date outside the range, or a malformed `room_id` |

Without `room_id`, `room_name` is the `ROOM_NAME` setting, not the HQ room's stored
name. The web app always sends `room_id`. It builds its Day view from one request per
room and its Week view from one request per day.

## Bookings

### The booking object

```json
{
  "id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60",
  "title": "Team sync",
  "description": "Quarterly planning",
  "start_at": "2026-12-06T10:00:00+03:00",
  "end_at": "2026-12-06T11:00:00+03:00",
  "status": "confirmed",
  "created_at": "2026-12-01T09:12:44.118302+03:00",
  "updated_at": "2026-12-01T09:12:44.118302+03:00",
  "room_id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
  "attendee_count": 6,
  "cancelled_by_office": false,
  "cancel_reason": null,
  "calendar_sync": "synced"
}
```

| Field | Notes |
|---|---|
| `status` | `"confirmed"` or `"cancelled"` |
| `attendee_count` | `null` when none was given |
| `cancelled_by_office` | `true` when an administrator cancelled it on the booker's behalf |
| `cancel_reason` | The reason that administrator gave; `null` otherwise. Who cancelled is not shown |
| `calendar_sync` | See [Conventions](#conventions). Never `null` in the answer to a create, cancel or retry |

This object is returned only to the booking's owner.

### POST `/bookings`

Book a room for the signed-in employee.

- **Access:** employee.
- **Body** (unknown fields, such as `employee_id` or `status`, are refused):

| Field | Type | Required | Rules |
|---|---|---|---|
| `title` | string | yes | 1 to 200 characters after trimming |
| `description` | string or null | no | At most 2000 characters after trimming. Blank becomes `null` |
| `start_at` | datetime with offset | yes | |
| `end_at` | datetime with offset | yes | |
| `room_id` | UUID or null | no | Omitted or `null`: the HQ room |
| `attendee_count` | integer or null | no | 1 to 500. Strict: `"8"`, `8.0` and `true` are refused |

```json
{
  "title": "Team sync",
  "start_at": "2026-12-06T10:00:00+03:00",
  "end_at": "2026-12-06T11:00:00+03:00",
  "room_id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
  "attendee_count": 6
}
```

- **Response `201`:** the booking object.
- **Checks, in this order.** The first that fails decides the answer.

| Step | Code | `detail` |
|---|---|---|
| Field validation | `422` | A list (see [Conventions](#conventions)) |
| End after start | `422` | `end_at must be after start_at.` |
| Slot grid | `422` | `Bookings must start and end on 30-minute boundaries (Asia/Kuwait time).` |
| Not in the past | `422` | `Bookings cannot start in the past.` |
| Office hours, if configured | `422` | `Bookings must be within office hours on a single day, …` |
| Technical maximum length | `422` | `A booking can be at most 8 hours long.` |
| Working days, if configured | `422` | `<day> is not a working day.` |
| Policy maximum length, if configured | `422` | `A booking can be at most <n> minutes long.` |
| Advance limit, if configured | `422` | `Bookings can be made at most <n> days in advance.` |
| Room exists | `422` | `Room not found.` |
| Room is active | `409` | `This room is not available for booking.` |
| Attendee count fits | `422` | `This room holds at most <n> people.`, or a message that the room's capacity is not set yet |
| No overlap | `409` | `The room is already booked for some or all of that time.` |

The numbers in the messages come from the settings (`SLOT_MINUTES`,
`MAX_BOOKING_DURATION_HOURS` and the optional rules). The optional rules are skipped
while they are unset. The technical maximum always applies.

- **Side effects:** inserts the booking. When Google Calendar sync is on, the same
  transaction records that an event must be created, and the request then makes one
  attempt and waits up to 10 seconds for it. If Google has not answered by then, the
  response says `"calendar_sync": "pending"` and the work continues in the background.

A booking cannot be changed after it is made. To move one, cancel it and book again.

### GET `/bookings/mine`

The signed-in employee's own bookings.

- **Access:** employee.
- **Query parameters:**

| Name | Type | Default | Rules |
|---|---|---|---|
| `scope` | `upcoming` or `past` | `upcoming` | |
| `limit` | integer | 100 | 1 to 200 |

- **Response `200`:** a list of booking objects. `calendar_sync` may be `null`.
  - `upcoming`: confirmed bookings that have not ended, including one in progress,
    soonest first.
  - `past`: bookings that have ended, and cancelled ones even if their time is still
    ahead, most recent first.

Every booking falls in exactly one of the two scopes. There is no `offset`: at most
`limit` rows are returned and there is no way to fetch the rest.

### GET `/bookings/{booking_id}`

One of the signed-in employee's bookings.

- **Access:** employee, own booking.
- **Response `200`:** the booking object. `calendar_sync` may be `null`.
- **Errors:** `404 {"detail": "Booking not found"}` when it does not exist or belongs to
  someone else; `422` for a malformed id.

### DELETE `/bookings/{booking_id}`

Cancel one of the signed-in employee's bookings. The record is kept.

- **Access:** employee, own booking.
- **Response `200`:** the booking object with `"status": "cancelled"`.
- **Errors:**

| Code | When |
|---|---|
| `404` | It does not exist or belongs to someone else |
| `409` | `This booking has already ended and cannot be cancelled.` |

- **Side effects:** sets the status; the time becomes free at once. When sync is on, the
  same transaction records that the event must be deleted, and one attempt is made as for
  a create.

Cancelling a booking that is already cancelled answers `200` and changes nothing about
the booking. With sync on, it asks Google to delete the event again, which is harmless.

### POST `/bookings/{booking_id}/calendar-sync`

Try the Google Calendar step for one of your bookings again, now. The booking itself is
not changed.

- **Access:** employee, own booking.
- **Body:** none.
- **Response `200`:** the booking object with the new `calendar_sync`.
- **Errors:** `404` when the booking does not exist or belongs to someone else.
- **Side effects:** when sync is on, resets the attempt count, raises the sync row's
  revision, and makes one attempt: a confirmed booking gets its event created or checked,
  a cancelled one has its event deleted. When sync is off, nothing is written and the
  answer says `"calendar_sync": "disabled"`.

There is no administrator endpoint for this. Failed syncs can also be requeued in bulk
with `backend/scripts/calendar_sync_retry.py`, which works on local databases only.

## Administration

Every path below is under `/api/v1/admin` and requires an administrator: `401` when
signed out, `403` for an employee. A test asserts that no route in this router lacks the
check (`backend/tests/test_admin_api.py`). Every operation that changes something writes
one `admin_audit` row in the same transaction as the change.

Administrators see bookers' names and emails and booking titles. Booking descriptions are
never returned by these endpoints.

### The admin room object

The room object from `GET /rooms`, plus `upcoming_bookings`: the number of confirmed
bookings in the room that have not ended.

```json
{
  "id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
  "name": "Meeting Room",
  "capacity": 10,
  "description": "Second floor",
  "amenities": ["display", "whiteboard"],
  "is_active": true,
  "upcoming_bookings": 3
}
```

### GET `/admin/rooms`

- **Response `200`:** every room, active or not, as admin room objects, ordered by name
  ignoring case.

### POST `/admin/rooms`

Create a room.

- **Body** (unknown fields are refused):

| Field | Type | Required | Rules |
|---|---|---|---|
| `name` | string | yes | 1 to 100 characters after trimming; unique ignoring case |
| `capacity` | integer | yes | 1 to 500. Strict: `"4"` is refused |
| `description` | string or null | no | At most 1000 characters |
| `amenities` | list of strings | no | Known codes only, at most 20. Duplicates are removed and the list is sorted. Default `[]` |

- **Response `201`:** the admin room object. The new room is active.
- **Errors:** `409` when the name is already used; `422` for invalid input.
- **Audit:** `room.create`, with the values created.

### PATCH `/admin/rooms/{room_id}`

Change some of a room's fields. Only the fields sent are changed.

- **Body** (unknown fields are refused): any of `name`, `capacity`, `description`,
  `amenities`, with the same rules as for creating.
- **Response `200`:** the admin room object.
- **Errors:**

| Code | When |
|---|---|
| `404` | `Room not found.` |
| `409` | The new name is already used by another room |
| `422` | `Nothing to change.` for an empty body; `A room's capacity cannot be removed, only changed.` for `"capacity": null`; invalid values |

- **Audit:** `room.update`, with `{"from", "to"}` for each field whose value changed. A
  request whose values all equal the current ones answers `200` and writes no audit row.

Existing bookings are never changed by an edit. A lower capacity applies to new bookings
only. `is_active` cannot be set here: use the two endpoints below.

### POST `/admin/rooms/{room_id}/deactivate` and `/activate`

Stop a room taking new bookings, or allow them again. Deactivating does not cancel or
move anything: the room's existing bookings stay exactly as they are.

- **Body:** a JSON object is required; `{}` is enough.

| Field | Type | Required | Rules |
|---|---|---|---|
| `reason` | string or null | no | At most 300 characters after trimming |

- **Response `200`:** the admin room object.
- **Errors:**

| Code | When |
|---|---|
| `404` | `Room not found.` |
| `409` | `The HQ room cannot be deactivated: V1 clients book it by default.` |

- **Audit:** `room.deactivate` or `room.activate`, with the reason and the number of
  upcoming bookings. A room already in the requested state answers `200` and writes no
  audit row.

A deactivated room disappears from `GET /rooms`, answers `404` on `GET /availability` and
refuses new bookings with `409`. Its existing bookings can still be listed and cancelled.

### GET `/admin/bookings`

Bookings of every employee, soonest first.

- **Query parameters** (all optional):

| Name | Type | Default | Meaning |
|---|---|---|---|
| `from` | date | | Bookings starting on or after this office date |
| `to` | date | | Bookings starting on or before this office date |
| `room_id` | UUID | | |
| `employee_id` | UUID | | The booker |
| `status` | `confirmed` or `cancelled` | | |
| `search` | string, at most 100 characters | | Case-insensitive match within the title, the booker's name or the booker's email |
| `calendar_sync` | `pending` or `failed` | | Only bookings whose `calendar_sync` in the answer is that value. Any other value is refused with `422`. While sync is off every booking shows `disabled`, so this matches nothing |
| `limit` | integer | 50 | 1 to 200 |
| `offset` | integer | 0 | 0 or more |

- **Response `200`:**

```json
{
  "total": 1,
  "bookings": [
    {
      "id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60",
      "title": "Team sync",
      "start_at": "2026-12-06T10:00:00+03:00",
      "end_at": "2026-12-06T11:00:00+03:00",
      "status": "cancelled",
      "room_id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
      "room_name": "Meeting Room",
      "attendee_count": 6,
      "employee_id": "5b0f6c1e-2a4d-4c8b-9f3a-7d1e2c3b4a59",
      "employee_name": "Layla Hassan",
      "employee_email": "layla.hassan@example.com",
      "created_at": "2026-12-01T09:12:44.118302+03:00",
      "cancelled_by_name": "Omar Saleh",
      "cancel_reason": "Room closed for maintenance",
      "calendar_sync": "synced"
    }
  ]
}
```

`total` is the number of bookings that match the filters, before `limit` and `offset`.
`cancelled_by_name` is the administrator who cancelled on the booker's behalf, or `null`.
With no filter the list starts at the oldest booking on record.

### POST `/admin/bookings/{booking_id}/cancel`

Cancel an employee's booking on their behalf, with a reason the booker will see.

- **Body** (unknown fields are refused):

| Field | Type | Required | Rules |
|---|---|---|---|
| `reason` | string | yes | 3 to 300 characters after trimming |

- **Response `200`:**

```json
{
  "id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60",
  "status": "cancelled",
  "cancel_reason": "Room closed for maintenance",
  "calendar_sync": "synced"
}
```

- **Errors:**

| Code | When |
|---|---|
| `404` | `Booking not found.` |
| `409` | `This booking is already cancelled.` or `This booking has already ended and cannot be cancelled.` |
| `422` | The reason is missing, too short or too long |

- **Side effects:** sets the booking's status, `cancelled_by` and `cancel_reason`, and
  records the calendar deletion when sync is on, as for an employee's own cancellation.
- **Audit:** `booking.cancel`, with the reason and the booking's employee, room and
  times.

This differs from `DELETE /bookings/{booking_id}`: cancelling a booking that is already
cancelled is `409` here and `200` there.

### GET `/admin/utilisation`

Per room, how much of the office's open time was booked over a period.

- **Query parameters:**

| Name | Type | Required | Rules |
|---|---|---|---|
| `from` | date | yes | |
| `to` | date | yes | Not before `from`; the period is at most 92 days, inclusive |

- **Response `200`:** one object per room, inactive rooms included, ordered by name.

```json
[
  {
    "room_id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
    "room_name": "Meeting Room",
    "is_active": true,
    "capacity": 10,
    "bookings": 12,
    "booked_minutes": 840,
    "open_minutes": 6000,
    "utilisation": 0.14,
    "average_attendees": 5.5
  }
]
```

| Field | Meaning |
|---|---|
| `open_minutes` | Open time on working days in the period: office hours if set, otherwise whole days. The same for every room |
| `booked_minutes` | Minutes of confirmed bookings that fall within open time |
| `bookings` | Confirmed bookings with at least one minute within open time |
| `utilisation` | `booked_minutes / open_minutes`, from 0 to 1, rounded to four places. `null` when the period has no open time |
| `average_attendees` | Mean of the attendee counts that were given, to one place. `null` when none were |

Cancelled bookings are not counted.

- **Errors:** `422` with `The period ends before it starts.` or
  `Choose a period of at most 92 days.`, or when either date is missing.

### GET `/admin/audit`

The audit trail, newest first.

- **Query parameters** (all optional):

| Name | Type | Default | Rules |
|---|---|---|---|
| `target_type` | `room`, `booking` or `employee` | | |
| `target_id` | UUID | | |
| `limit` | integer | 50 | 1 to 200 |
| `offset` | integer | 0 | 0 or more |

- **Response `200`:** a list. Unlike `GET /admin/bookings`, there is no wrapper object
  and no `total`.

```json
[
  {
    "id": "f1a2b3c4-d5e6-4f70-8a91-b2c3d4e5f607",
    "created_at": "2026-12-05T14:03:27.551204+03:00",
    "actor_name": "Omar Saleh",
    "action": "booking.cancel",
    "target_type": "booking",
    "target_id": "3d9a4e72-6f1b-4c0d-8a55-2b7e9c1f4d60",
    "reason": "Room closed for maintenance",
    "detail": {
      "employee_id": "5b0f6c1e-2a4d-4c8b-9f3a-7d1e2c3b4a59",
      "room_id": "8c2f1d7a-4b3e-4f6a-a1c9-0e5d7b2f9a31",
      "start_at": "2026-12-06T07:00:00+00:00",
      "end_at": "2026-12-06T08:00:00+00:00"
    }
  }
]
```

`action` is one of `room.create`, `room.update`, `room.deactivate`, `room.activate`,
`booking.cancel`, `role.grant` and `role.revoke`. `actor_name` is `null` for a role
change, which is made outside the application. The contents of `detail` for each action
are listed in [DATA_MODEL.md](DATA_MODEL.md#audit-detail-by-action). Times inside `detail` are
stored as written, in UTC; `created_at` is in the office time zone.

The trail is read-only. No endpoint edits or deletes an entry.

### GET `/admin/policies`

The booking rules in force. They are environment settings, changed by a redeploy and not
through the API.

- **Response `200`:**

```json
{
  "office_timezone": "Asia/Kuwait",
  "slot_minutes": 30,
  "office_open": "08:00",
  "office_close": "18:00",
  "working_days": ["mon", "tue", "wed", "thu", "sun"],
  "max_booking_minutes": null,
  "max_advance_days": null
}
```

`office_open`, `office_close`, `working_days`, `max_booking_minutes` and
`max_advance_days` are `null` while the rule is not set. The technical maximum
(`MAX_BOOKING_DURATION_HOURS`) is not included in this answer. Employees have no
endpoint that returns these rules.

## Not implemented

These are absent from the code. They are listed so that nobody looks for them.

| Not in the API | Status |
|---|---|
| Editing or rescheduling a booking | Not built. Recorded in the roadmap as a possible future enhancement |
| Password reset or change | Not built. A password can be reset only with `python -m app.seed --reset-password` against the database |
| Listing, creating, deactivating or editing employees | Not built. Role changes are made outside the API |
| Granting or revoking the administrator role | Deliberately not an API operation |
| `GET /calendar` (multi-day, multi-room) | Proposed in the V2 design draft; not built. The web app uses `GET /availability` |
| Room finder (`GET /rooms/find`), "Find a Room" | **Cancelled** on 2026-12-13. Nothing of it exists in the code |
| Recurring bookings, invitations, notifications to bookers | Not built |
| An endpoint that tells employees the booking policies | Not built; `GET /admin/policies` is for administrators |

## Inconsistencies and unverified behaviour

Found while writing this reference. The code is described above as it is; nothing here
was changed.

1. **Two list shapes.** `GET /admin/bookings` answers `{"bookings": [...], "total": n}`.
   `GET /admin/audit` answers a bare list with no total, so a client cannot tell how many
   entries exist.
2. **Two meanings of cancelling twice.** An employee's own repeated cancellation is
   `200`; an administrator's is `409`.
3. **Two `422` shapes**, as described under [Conventions](#conventions).
4. **`GET /bookings/mine` cannot page.** It has `limit` but no `offset`.
5. **`GET /availability` without `room_id`** names the room from the `ROOM_NAME` setting,
   which can differ from the HQ room's stored name after an administrator renames it.
6. **Two messages for one duplicate room name.** Normally
   `A room named 'Meeting Room' already exists.`; if two requests race, the loser gets
   `A room with that name already exists.` Both are `409`.
7. **Unverified: `PATCH /admin/rooms/{room_id}` with `"name": null` or
   `"amenities": null`.** The request model accepts `null` for both. Reading the code,
   the value would be written to a column that does not allow `NULL`, the database would
   refuse it, and the handler's error path re-raises anything that is not a duplicate
   name, which would produce a `500` instead of a `422`. No test covers these two bodies
   (`"capacity": null` is tested and answers `422`). This was not executed; it needs a
   test against a database to confirm.
8. **Unverified: NUL characters in room fields and in `search`.** Booking and
   registration fields reject a NUL character with `422`, because PostgreSQL text cannot
   store one. A room's `name` and `description`, and the `search` parameter of
   `GET /admin/bookings`, have no such check. By the same reasoning as the booking
   fields, a NUL there would reach the database and fail. Only an administrator can send
   these requests. Not executed.
