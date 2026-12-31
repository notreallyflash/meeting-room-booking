# Atrium operations runbook

This runbook helps an operator recognise a problem, investigate it safely, and find the
right procedure or the right person. It does not contain recovery procedures of its own.
Where a reviewed procedure exists, in [DEPLOYMENT.md](../DEPLOYMENT.md), this document
links to it. Where none exists, the item is labelled an **operational gap** and the
instruction is to stop and escalate, not to improvise.

Every diagnostic here is taken from the application's code and the existing reviewed
documents. Nothing in production was inspected while writing it.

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
> In this runbook they are the meaning of `"calendar_sync":"ok"` in section 1 and the
> `invalid_grant` pattern in section 7. Everything else in this document describes the
> deployed branch as well. The pull request that added this text changed documentation
> only: it neither integrates nor deploys that code. **Remove or revise this note, and
> the paragraph "On the deployed branch" in section 7, in the same change that
> integrates the feature branch.**
>
> **When diagnosing production today** (the deployed code, `46d429b`):
>
> - `"calendar_sync":"ok"` does **not** mean the Google credentials are working. After
>   the refresh token expires or is revoked, each booking created or cancelled from
>   then on goes pending and is retried eight times over about an hour. During that
>   hour nothing is failed and nothing is overdue, so health can stay `ok`. The early
>   sign is `invalid_grant` in the log.
> - When a booking's eighth attempt fails, its sync becomes failed, health turns
>   `degraded`, and only the booker can retry it.
> - A failed sync row of any age, including one for a booking that ended long ago,
>   keeps health `degraded` until that booking is retried successfully.

Related documents:

- [DEPLOYMENT.md](../DEPLOYMENT.md): the reviewed production procedures. It is the
  authority for anything that changes production.
- [ARCHITECTURE.md](ARCHITECTURE.md): how the system works.
- [API_REFERENCE.md](API_REFERENCE.md): what each status code and message means.
- [DATA_MODEL.md](DATA_MODEL.md): the tables behind the symptoms.
- [REFERENCE.md](REFERENCE.md): settings, sign-in protection and Google Calendar detail.
- [DEVELOPMENT.md](DEVELOPMENT.md): local environments.
- [ATRIUM_MASTER_ROADMAP.md](ATRIUM_MASTER_ROADMAP.md): status and open decisions.

## Contents

- [Read this first](#read-this-first)
- [1. Service health](#1-service-health)
- [2. Start-up failures](#2-start-up-failures)
- [3. Database connectivity](#3-database-connectivity)
- [4. Sign-in and sessions](#4-sign-in-and-sessions)
- [5. Registration and email](#5-registration-and-email)
- [6. Booking conflicts and availability](#6-booking-conflicts-and-availability)
- [7. Google Calendar sync](#7-google-calendar-sync)
- [8. The background worker and restarts](#8-the-background-worker-and-restarts)
- [9. Administrator operations and the audit trail](#9-administrator-operations-and-the-audit-trail)
- [10. Logging, known limits and escalation](#10-logging-known-limits-and-escalation)
- [Operational gaps](#operational-gaps)

## Read this first

### Who may do what

| Role | May do | May not do |
|---|---|---|
| **Owner**: the project owner, who holds the hosting, database, email and Google accounts | Everything that touches production: deploys, migrations, environment settings, production SQL from the reviewed procedures, the Google token | Improvise a production change that no reviewed procedure covers |
| **Office Administrator**: an employee with the `admin` role | Work in the Admin tab: see all bookings, cancel on someone's behalf with a reason, manage rooms, read utilisation and the audit trail | Anything outside the application |
| **Employee** | Their own bookings, including retrying their own booking's calendar sync | |
| **Anyone investigating** | Read the public health endpoints, reproduce a problem as an ordinary user with their own account, read this documentation | Access hosting dashboards, the production database or logs unless they are the owner |

Deployment, migrations and every production change are **owner-run**. If you are not the
owner, your part ends with a clear report to the owner.

### Rules that hold in every situation

- **Never delete or edit** bookings, `calendar_sync` rows or `admin_audit` rows. A
  booking is cancelled, never removed. The audit trail is append-only by design.
- **Never bypass a safeguard**: the overlap constraint, the origin check, sign-in
  throttling, `ssl=verify-full`, or a script's refusal to connect.
- **Never run SQL against production** unless a reviewed procedure in DEPLOYMENT.md
  covers exactly that action. Today that means the administrator role procedure in
  [section 12](../DEPLOYMENT.md#12-office-administrators-migration-0012) and nothing
  else.
- **Never insert an employee or a password hash by hand**, and never reset a production
  password with an unreviewed script (DEPLOYMENT.md, section 12).
- **Never put a secret** (a database URL, a token, a key, a password) into a ticket, a
  chat, a log or a document.
- **Do not use uptime monitors or keep-alive scripts** against the hosted service
  (DEPLOYMENT.md, section 8).
- **When no reviewed procedure fits, stop and escalate.**

### Local and hosted are different

| | Local development | Hosted production |
|---|---|---|
| Who operates it | The developer | The owner only |
| Database | A disposable container on the developer's machine | The production database; never connected to from a development workflow |
| Operator scripts in `backend/scripts/` | Usable: they accept only a database on the machine they run on | **Not usable.** `admin_role.py`, `calendar_sync_status.py` and `calendar_sync_retry.py` refuse a remote database by design |
| Password reset | `python -m app.seed --reset-password` | No reviewed procedure |
| Logs | The terminal running the API | The hosting platform's log, read by the owner |

Sections below say which column each step belongs to.

### What is known about production

The last recorded observations of production are dated **2026-12-14** or earlier
(DEPLOYMENT.md; roadmap, section 12.2). They have not been re-checked, and the repository
cannot show the current state.

- Google Calendar sync was observed enabled on 2026-12-14. The OAuth app was External and
  in Testing, so the refresh token expires **seven days after each sign-in**. No later
  sign-in is recorded. Whether sync works now **requires owner verification**. Assume
  nothing.
- Registration was last observed enabled on 2026-12-14, left on temporarily. Its current
  setting **requires owner verification**.

Check the present state with the public endpoints in section 1 before reasoning from any
dated statement.

## 1. Service health

There are two endpoints. Both are public and both answer `200` whenever the process can
answer at all. **Read the body, not the status code.**

| Endpoint | What a response proves | What it does not prove |
|---|---|---|
| `GET /api/v1/health/live` answers `{"status":"ok"}` | The process is running and serving requests | Anything about the database, the schema, Google or email. It does no database work |
| `GET /api/v1/health` reports `"database":"ok"` | One `SELECT 1` succeeded within 2 seconds | That the schema is migrated, that any table exists, or that sign-in works |
| `GET /api/v1/health` reports `"database":"unavailable"` | That query failed or took longer than 2 seconds, once | Why. The endpoint does not log the reason |
| `"calendar_sync":"off"` | The three `GOOGLE_*` settings are not all set in this process | |
| `"calendar_sync":"ok"` | This process's worker is running, its last round and count succeeded, Google has not refused the credentials since this process's last successful sync, no sync row of a booking that has not ended is `failed`, and no due work has waited more than 15 minutes | That Google holds the right events, or that the token will still work tomorrow |
| `"calendar_sync":"degraded"` | At least one of those conditions does not hold | Which one. See section 7 |

Neither endpoint checks the schema revision. Both stay green on a database that has not
been migrated (DEPLOYMENT.md, section 9, "Health checks are not schema checks"). Only
real use (sign in, book, cancel, open Admin) shows that the application works.

**Symptoms.** The site does not load, loads slowly, or shows "server is waking up".

**What to inspect.** The two endpoints above, in that order.

**Likely causes.**

- The hosted service sleeps when idle and takes about a minute to start; the database
  host also suspends when idle and resumes within seconds (DEPLOYMENT.md, section 1). A
  slow first load, and one `unavailable` straight after a wake-up, are expected.
- `live` does not answer at all after a few minutes: the process is not running. See
  section 2.
- `database` stays `unavailable`: see section 3.

**Safe diagnostic steps.** Request each endpoint once, wait, and request `/health` once
more if the first answer said `unavailable`. Do not poll in a loop.

**Authorised action.** Anyone: wait and retry, then report. Owner: the checks in
[DEPLOYMENT.md, section 13](../DEPLOYMENT.md#13-routine-operations-checklist).

**Stop and escalate** to the owner when `live` does not answer after several minutes, or
`database` is still `unavailable` on a second request a minute later.

## 2. Start-up failures

The API validates its configuration before it accepts requests and refuses to start on an
unsafe or incomplete one. A message names the variable at fault and never prints its
value.

**Symptoms.** A deploy does not become healthy; `health/live` never answers; locally,
the `uvicorn` command exits with an error.

**What to inspect.** The start-up output: the terminal locally, the hosting platform's
log in production (owner).

**Likely causes supported by the code.**

| Message contains | Meaning |
|---|---|
| `LOGIN_THROTTLE_HASH_SECRET is not set` | The required secret is missing |
| `REGISTRATION_ENABLED=true needs these settings too:` | Registration is on without the listed settings |
| A message ending `(see README, Google Calendar)` | The three `GOOGLE_*` settings are set, but the OAuth client file cannot be used |
| `GOOGLE_OAUTH_CLIENT_FILE must be outside the repository` | The client file's path is inside the checkout |
| `the database URL must be a valid URL starting with postgresql+asyncpg://` | The URL uses another driver or form |
| `sslmode / channel_binding` | The URL carries parameters the driver does not accept |
| `a database on another machine needs ?ssl=verify-full` | A remote database URL without verified TLS |
| `CORS_ORIGINS`, `APP_BASE_URL`, `TRUSTED_PROXIES`, `CLIENT_IP_HEADER` | The value is not in the exact form required; the message states the form |
| `SESSION_COOKIE_SECURE=false is only for local development` | An insecure cookie with a non-local origin |
| `OFFICE_OPEN`, `OFFICE_CLOSE`, `WORKING_DAYS`, `SLOT_MINUTES`, `MAX_BOOKING_MINUTES`, `MAX_BOOKING_DURATION_HOURS`, an unknown time zone | A booking-policy setting is inconsistent |

A successful start logs two lines worth knowing: one beginning `Database TLS:`, which
says how the connection is secured without naming the host, and
`Google Calendar sync: on (...)` or `Google Calendar sync: off`.

Messages that say "see README, *section*" refer to the section of that name in
[REFERENCE.md](REFERENCE.md).

**Safe diagnostic steps.** Read the message. Compare the named variable with
[REFERENCE.md, "Configuration"](REFERENCE.md#configuration) and
[DEPLOYMENT.md, section 2](../DEPLOYMENT.md).

**Authorised action.** Locally: correct `.env` and restart. Production: the owner
corrects the setting and redeploys, following DEPLOYMENT.md.

**Stop and escalate** if the fix would mean weakening a check, for example removing
`ssl=verify-full`. The answer is to correct the setting, never to relax the rule.

The application does not check the schema revision at start-up. A process that starts
cleanly against an unmigrated database fails later, on the first request that needs a
missing table or column. See section 3.

## 3. Database connectivity

**Symptoms.**

- `/api/v1/health` reports `"database":"unavailable"`.
- Sign-in, the schedule or bookings fail with a server error. The web app shows a
  generic message; it never shows the server's error text.
- The first request after an idle period is slow.

**What to inspect.** `/api/v1/health`, twice, a minute apart. Then, owner only, the log
at the time of a failing request. The health check itself does not log why the database
was unavailable; the reason appears at the first real request that needs the database.

**Likely causes supported by the code and the reviewed documents.**

- **The database host was idle and is resuming.** Expected; the next request succeeds.
  The connection pool checks each connection before use, so connections dropped during a
  suspension are replaced without an error.
- **A connection attempt timed out.** Opening a connection is given 10 seconds.
- **TLS or certificate configuration.** DEPLOYMENT.md, section 9, step 11 has a table of
  log messages (`root certificate file ... does not exist`, `CERTIFICATE_VERIFY_FAILED`,
  `connection is insecure`) and what each means.
- **The schema is not at the revision the code expects.** The log shows
  `relation "..." does not exist` or a missing column. This is not a connectivity fault:
  health stays green.

**Safe diagnostic steps.** Repeat the health request once. Reproduce with one sign-in.
Note the time, so the owner can find the log lines.

**Authorised action.**

- Anyone: wait, retry once, report with the time and what was tried.
- Owner: follow the table in DEPLOYMENT.md, section 9, step 11, and
  [section 4](../DEPLOYMENT.md) for the connection string. A schema problem is a
  migration matter: [section 5](../DEPLOYMENT.md), with approval.

**Stop and escalate.**

- Never weaken `ssl=verify-full` to make a connection work.
- Never run Alembic against production from a development checkout (roadmap rule 6).
- **Operational gap:** data loss, corruption, or a need to restore. No reviewed
  backup-restoration procedure exists. See [Operational gaps](#operational-gaps).

**Local.** `docker compose ps` shows whether the container is healthy. See
[DEVELOPMENT.md, "Troubleshooting local setup"](DEVELOPMENT.md#troubleshooting-local-setup).

## 4. Sign-in and sessions

**Symptoms and what each answer means.**

| What the employee sees | API answer | Meaning |
|---|---|---|
| "Invalid email or password" | `401` from `POST /auth/login` | One answer for a wrong password, an unknown email, a deactivated account and an account without a password. The server deliberately does not say which |
| Told to wait | `429` with `Retry-After` | Too many failed attempts from this address or for this email in the current window |
| Told to try again in a moment | `503` with `Retry-After: 1` | Too many password checks running at once. It clears by itself |
| A generic server error | `500` | Usually the database: see section 3 |
| Sign-in appears to do nothing, or is refused at once | `403` `Cross-origin request refused.` | The page's origin is not in `CORS_ORIGINS`. A configuration matter |
| Sent back to the sign-in page while working | `401` on any request | The session ended |

**Why a session ends.** It reaches its fixed lifetime (`SESSION_HOURS`, default 12; use
does not extend it). The employee signed out. The account's active flag changed. The
password was reset with the seed script. Or the role was revoked, which does not end the
session but makes Admin requests answer `403` from the next request.

**What to inspect.**

- Ask what the employee saw and when. Do not ask for their password.
- For a suspected `429`: whether many people share one network address. Behind a proxy,
  the address the application counts depends on `TRUSTED_PROXIES` and `CLIENT_IP_HEADER`
  ([DEPLOYMENT.md, section 3](../DEPLOYMENT.md)). Which of these production uses
  requires owner verification.
- Owner only: the log line
  `Login throttle: account limit exceeded for account key ...`. It identifies the
  account by a hash prefix, not by email, and gives the source address of the request
  that crossed the limit.

**Likely causes.** A mistyped or forgotten password. Repeated failures that tripped the
limit (per email: `LOGIN_MAX_FAILURES_PER_ACCOUNT`, default 10; per address:
`LOGIN_MAX_FAILURES_PER_IP`, default 50; window `LOGIN_RATE_WINDOW_SECONDS`, default 900
seconds). An expired session.

**Authorised action.**

- A throttled account or address: **wait for the window to pass.** A successful sign-in
  is not possible while the limit is exceeded, and nothing is locked permanently. There
  is no procedure to clear a counter, and none is to be invented.
- An expired session: sign in again.
- A forgotten password, locally: `python -m app.seed --reset-password`.

**Stop and escalate.**

- **Operational gap: a forgotten production password.** The application has no password
  reset (roadmap D6), and DEPLOYMENT.md, section 12 forbids resetting a password with an
  unreviewed script or inserting a hash by hand. Report to the owner.
- **Operational gap: deactivating or reactivating a production account.** The database
  ends an account's sessions when its active flag changes, and DEPLOYMENT.md mentions
  deactivation, but no reviewed step-by-step procedure for doing it in production is
  written in the repository. Report to the owner.
- A pattern of `429` across many employees at once, which suggests the address
  configuration in DEPLOYMENT.md, section 3 needs the owner's attention.

## 5. Registration and email

Registration is optional and off unless `REGISTRATION_ENABLED=true`.
`GET /api/v1/auth/registration` answers `{"enabled": true}` or `{"enabled": false}` and
is the way to see the current setting. Do not rely on a dated statement.

**Symptoms and what each answer means.**

| Symptom | Meaning |
|---|---|
| No sign-up page; registration endpoints answer `404` | Registration is off |
| "Check your inbox", but no email arrives | The request was accepted. The same answer is given whether or not the address already has an account, and whether or not the email could be sent |
| `422` naming allowed domains | `REGISTRATION_EMAIL_DOMAINS` does not include the address's domain |
| `429` | Too many requests from this address (`REGISTRATION_MAX_PER_IP`, default 10) or for this email (`REGISTRATION_MAX_PER_EMAIL`, default 3) in the window. These are never refunded |
| The link says it has expired (`410`) | The link is genuine and older than `REGISTRATION_LINK_MINUTES` (default 30) |
| The link "can't be used" (`400`) | It was already used, was altered in transit, or the address now has an account. One answer for all three |
| The account exists but sign-in fails | Completing registration does not sign in. The employee signs in afterwards with the password they chose |

**What to inspect.**

- `GET /api/v1/auth/registration`.
- Ask the person to check spam or junk, and whether an account may already exist: in
  that case the email is a short notice, not a link.
- Owner only: the log for `Registration email could not be sent (...)`. It records the
  kind of error and, for a refusal, the provider's status code and a cleaned reason. It
  never records the address or the link.

**Likely causes supported by the code and DEPLOYMENT.md, section 7.**

- The mail provider refused or could not be reached. Sending is attempted once. Nothing
  is retried and there is no fallback to another provider.
- The provider rewrote the sender or the link, or the recipient's mail system filtered
  the message (DEPLOYMENT.md, section 7).
- The link expired, or was opened twice.
- The address had already asked three times in the window.

**Safe diagnostic steps.** Ask for a new link once, after the window if a `429` was
shown. A new request is safe: nothing is stored for a request except its rate-limit
counters, and no account exists until a link is completed.

**Authorised action.**

- Anyone: ask for a new link; wait out a `429`.
- Owner: the delivery checks in [DEPLOYMENT.md, section 7](../DEPLOYMENT.md). Switching
  registration on or off is a production setting change and an onboarding policy
  decision (roadmap D15).

**Stop and escalate.**

- Email is not arriving for anyone: owner, DEPLOYMENT.md, section 7.
- Someone needs an account and registration is off or failing: **do not create an
  employee by hand.** DEPLOYMENT.md, section 12 ("If no account is suitable") lists the
  permitted options, each of which needs its own review.
- An account was created that should not exist. While registration is on, anyone who can
  receive email at an allowed address can register. **Operational gap:** there is no
  reviewed procedure for removing or deactivating an account in production.

## 6. Booking conflicts and availability

Most reports in this area are the system working as designed. Establish which rule
applied before treating anything as a fault.

**Symptoms and what each answer means.**

| Symptom | API answer | Meaning |
|---|---|---|
| "The room is already booked for some or all of that time." | `409` | Another confirmed booking overlaps in that room. Someone else may have booked between the page loading and the request |
| "This room is not available for booking." | `409` | The room was deactivated |
| A room has vanished from the schedule | `404` from availability | The room was deactivated after the page loaded |
| A booking is refused for its time | `422` with a specific message | A rule: slot boundaries, in the past, outside office hours, not a working day, too long, too far ahead |
| An attendee count is refused | `422` | It exceeds the room's capacity, or the room's capacity is not set, in which case any count is refused |
| "This booking has already ended and cannot be cancelled." | `409` | Only bookings that have not ended can be cancelled |
| A booking cannot be changed | | Bookings cannot be edited. Cancel and book again |
| Two bookings appear to overlap | | See below |

**What to inspect.**

- The exact message. Each rule has its own
  ([API_REFERENCE.md, "POST /bookings"](API_REFERENCE.md#post-bookings)).
- The room, date and time as shown in the office time zone. All times are displayed in
  the office time zone whatever the device is set to.
- The rules in force: an Office Administrator can read them under Admin, or with
  `GET /api/v1/admin/policies`. They are environment settings, not data.
- Whether the room is active: Admin, Rooms.

**Likely causes.** A genuine conflict. A policy the employee did not know. A room
deactivated by an administrator; the audit trail shows who, when and why. A stale page:
the schedule refreshes when the tab regains focus.

**About apparent double bookings.** The database refuses two confirmed bookings in the
same room whose times overlap, whatever the application does. Before reporting one,
check that the two bookings are in the same room, that both are confirmed and not
cancelled, and that their times truly overlap: one ending at 11:00 and one starting at
11:00 do not. One person may hold bookings in two different rooms at the same time; that
is allowed.

**Authorised action.**

- Employee: choose another time or room; cancel their own booking.
- Office Administrator: cancel a booking on someone's behalf with a reason; reactivate a
  room; set a room's capacity.
- Owner: change a booking policy, which is an environment setting and needs a redeploy.
  The company's policies are recorded as awaiting confirmation (roadmap D5).

**Stop and escalate.**

- Two confirmed bookings in the same room that truly overlap. This should be impossible.
  Record both booking ids and times, change nothing, and report to the owner.
- **Never** delete a booking, edit one in the database, or touch the overlap constraint
  to "make room".
- A cancelled booking cannot be restored. There is no procedure to un-cancel one; the
  booker books again if the time is still free.

## 7. Google Calendar sync

Sync is optional. A booking is committed before Google is called, and Google can neither
prevent nor undo it. **A sync problem is never a reason to doubt or alter a booking.**

Do not assume sync is working. The last recorded observation is dated 2026-12-14, and the
token then in use expired seven days after its sign-in unless it was renewed.

### What the states mean

| Where | State | Meaning |
|---|---|---|
| A booking | `synced` | Google matched the booking when last attempted or checked |
| A booking | `pending` | Not done yet. The worker retries by itself: after 30 seconds, then 1, 2, 5, 10, 15 and 30 minutes |
| A booking | `failed` | Retrying stopped, after 8 attempts or on an error that retrying cannot fix. It stays failed until someone retries it |
| A booking | `disabled` | Sync is off on this server |
| A booking | no state | Sync is on but this booking predates it. Bookings made before sync was enabled were not backfilled (roadmap D8) |
| Health | `off`, `ok`, `degraded` | See section 1 |

The booker sees a failure themselves: a "Google Calendar not updated" marker on the
booking, with **Try again** in its details.

### Symptoms

- A booking is missing from the shared calendar, or a cancelled booking's event is still
  there.
- Bookings show as pending for a long time, or as not updated.
- `/api/v1/health` reports `calendar_sync: degraded`.

### What to inspect

1. `/api/v1/health`: is it `off`, `ok` or `degraded`?
2. Whether the problem affects one booking or all recent ones.
3. Owner only, in the log:
   - the counts line, every 5 minutes:
     `Google Calendar sync: ok pending=0 failed=0 oldest_due=0s last_success=40s`
     (the first word is the health word);
   - `Google Calendar sync gave up on booking <id> after <n> attempt(s): <reason>`;
   - `invalid_grant`, with the hint that the refresh token expired or was revoked;
   - `Google Calendar event of booking <id> was deleted in Google`;
   - `Google Calendar sync worker round failed`.
4. Locally only: `scripts/calendar_sync_status.py` prints counts by state. It refuses a
   remote database, so it cannot be used for production.

### Likely causes supported by the code

| Pattern | Likely cause |
|---|---|
| Every recent booking pending and staying pending, health `degraded`; `invalid_grant` in the log | The refresh token expired or was revoked. Nothing is marked failed for this: each booking is tried again about every 30 minutes and syncs by itself once the account is reconnected. With the OAuth app External and in Testing, this happens seven days after each sign-in |
| Pending for a while, then synced | Google was slow or briefly unavailable, or the service was asleep. Normal |
| Pending while nobody is using the site | The hosted service sleeps when idle, and nothing is retried while it sleeps. Work resumes at the next request |
| One booking failed; health `degraded` | Its event was deleted by hand in Google Calendar. By default (`GOOGLE_CALENDAR_RESTORE_DELETED` off) this is marked failed on purpose so that someone sees it |
| `degraded` with no failed bookings | The worker has not completed a round for 2 minutes, a round or the backlog count failed, or due work has waited more than 15 minutes. Often a database interruption |
| An old booking has no event | It was made before sync was enabled |
| An event shows an old room name | Renaming a room does not update existing events |
| A duplicate or stray event | Idempotency is best effort. This cannot be ruled out completely |

One failed row keeps health `degraded` until that booking is retried successfully.
`degraded` therefore does not by itself mean that sync is broken now.

**On the deployed branch** (`46d429b`; see the note at the top), two things differ from
the table above.

- **An expired or revoked refresh token.** The pattern is "recent bookings pending, then
  failed", and health lags behind it. Each booking created or cancelled after the expiry
  is tried at once and then again after about 30 seconds, 1, 2, 5, 10, 15 and 30
  minutes: eight attempts in a little over an hour, longer if the service sleeps in
  between. Until a booking's eighth attempt fails it is pending and waiting its turn,
  which health does not count, so health can still say `ok` for about the first hour.
  Then that booking becomes failed, health becomes `degraded`, and each such booking
  needs its booker to press **Try again** after the account is reconnected. Bookings
  that were already synced are not affected. `invalid_grant` appears in the log from
  the first attempt, so the log shows the problem before health does.
- **Old failures.** A failed row counts however long ago its booking ended, so the
  sentence above applies to every failed row, not only to bookings still to come.

### Authorised action

- **Pending:** nothing. Wait. The worker retries by itself.
- **Failed, one booking:** the **booker** opens the booking and presses **Try again**.
  Only the booker can. The API allows the retry for the signed-in employee's own booking
  only; Office Administrators and other employees get `404`.
- **Token expired or revoked:** the **owner** renews it with the procedure in
  [DEPLOYMENT.md, section 11, "Creating or renewing the production token"](../DEPLOYMENT.md#11-google-calendar-sync-design-g15-optional-off-by-default).
  That section is the procedure; this runbook does not restate it. While the OAuth app is
  in Testing this is needed about every seven days.
- **After a renewal:** pending bookings recover by themselves. Each failed booking needs
  its own booker to press Try again.
- **Locally:** `scripts/calendar_sync_retry.py` requeues failed rows on a local database
  (dry run unless `--apply`).

### Stop and escalate

- **Never** delete, edit or insert `calendar_sync` rows.
- **Never** edit or delete events in the shared calendar by hand to "fix" a difference.
  A hand-deleted event is itself a cause of failed syncs.
- Do not switch on `GOOGLE_CALENDAR_RESTORE_DELETED` in production as a remedy.
  DEPLOYMENT.md says to leave it unset until its restore has been rehearsed.
- **Operational gap: bulk retry in production.** There is no way for an operator or an
  administrator to retry other people's failed bookings in production. The bulk script
  is local-only, and using it against production needs the owner's approval of a
  procedure that does not exist yet (roadmap D9).
- **Operational gap: backfill.** No procedure creates events for bookings made before
  sync was enabled (roadmap D8).
- The long-term ownership of the Google Cloud project, OAuth client and shared calendar
  is undecided (roadmap D17), as is a permanent fix for the seven-day expiry (D7).
  Questions about either go to the owner and the supervisor.

## 8. The background worker and restarts

The sync worker is a task inside each API process. It exists only when Google Calendar
sync is configured. There is no separate worker service and no scheduler.

**What it does.** About every 15 seconds it claims up to 10 due sync rows and attempts
each. Once a minute it counts the backlog, and it checks a few upcoming synced events
for deletion by hand. Every 5 minutes it logs the counts line shown in section 7.

**What a restart means.**

| Event | Effect |
|---|---|
| A deploy or restart | The worker stops and in-flight attempts are given time to finish. On start it looks for due rows and expired leases, which is its normal work; there is no special recovery step |
| The process is cut off mid-attempt | That booking's lease expires after 180 seconds, and the next round takes it over. The work is delayed, not lost |
| The hosted service sleeps | No worker runs. Pending work waits for the next request to wake the service |
| The first minute after a start | Health can say `ok` before the backlog has been counted for the first time |
| More than one process | Each runs its own worker. Leases in the database keep them off the same booking. The health word describes only the process that answered |

Other state is also per process and is rebuilt after a restart: Google access tokens are
fetched again as needed, and the password-hashing queue starts empty. **Sessions and
throttle counters are in the database and survive a restart**: employees stay signed in,
and a throttled address stays throttled.

**Symptoms.** `calendar_sync: degraded` shortly after a deploy; pending bookings that do
not move.

**What to inspect.** Section 7's steps. Owner: the log for
`Google Calendar sync worker started` after the start, and for
`Google Calendar sync worker round failed`.

**Authorised action.** Wait several minutes after a start before judging. Restarting or
redeploying the hosted service is owner-run
([DEPLOYMENT.md, section 9](../DEPLOYMENT.md)); Auto-Deploy is recorded as off.

**Stop and escalate** when health stays `degraded` for more than about 15 minutes after
a start with no failed bookings, or the worker's start line is absent from the log while
the start-up line says sync is on. No procedure covers a worker that will not run;
report the log lines to the owner.

## 9. Administrator operations and the audit trail

### What an Office Administrator can and cannot do

| Can, in the Admin tab | Cannot |
|---|---|
| See every employee's bookings, with the booker's name and email | See booking descriptions |
| Cancel a booking on someone's behalf, with a reason of 3 to 300 characters that the booker sees | Edit, move or restore a booking |
| Create and edit rooms; deactivate and reactivate them | Delete a room, or deactivate the first room (Classroom, the HQ room) |
| Read utilisation, the audit trail and the booking rules | Change the booking rules; they are environment settings |
| | Create, deactivate or change employees; grant or revoke the administrator role |
| | Retry another person's calendar sync |

Deactivating a room stops new bookings in it and hides it from the schedule. It does not
cancel or move the room's existing bookings.

### Reading the audit trail

Every change made through Admin writes one row, in the same transaction as the change.

| Entry | Meaning |
|---|---|
| `room.create`, `room.update`, `room.deactivate`, `room.activate` | A room change. `room.update` lists each changed field with its old and new value |
| `booking.cancel` | An administrator cancelled someone's booking. The reason is recorded and shown to the booker |
| `role.grant`, `role.revoke` | A role change. It has no actor inside the application and is shown as "Owner (operator tool)", because roles are changed outside the application |
| No entry | A request that changed nothing writes no row: an edit with unchanged values, or deactivating a room that is already inactive |

An employee's own cancellation is not an administrator action and has no audit row.

The contents of each entry are described in
[DATA_MODEL.md](DATA_MODEL.md#audit-detail-by-action).

### Symptoms and handling

| Symptom | Meaning | Action |
|---|---|---|
| An employee opening `/admin` sees a notice | They are not an administrator. The API answers them `403` | None |
| An administrator suddenly gets `403` | Their role was revoked. It applies from the next request | Owner, if unexpected |
| "This booking is already cancelled." | A second cancellation by an administrator is refused | None |
| A room name is refused with `409` | Names are unique, ignoring case | Choose another name |
| "A room's capacity cannot be removed, only changed." | A capacity can be set and changed, never cleared | Set the correct value |
| An audit entry is wrong, or has a poor reason | Entries cannot be edited or deleted | See below |

**Authorised action.**

- Office Administrator: everything in the left column above.
- Owner: granting and revoking the role, with the reviewed procedure P0 to P5 in
  [DEPLOYMENT.md, section 12](../DEPLOYMENT.md#12-office-administrators-migration-0012).
  That section includes its own table for an interrupted or failed step. Locally,
  `scripts/admin_role.py`.

**Stop and escalate.**

- **Never** edit or delete an audit row, and never try to remove the trigger that
  protects the table. A mistake is corrected by a further, audited action (for example
  revoking a role granted in error), so that the record of the mistake remains.
- A wrong audit entry that no further action can correct, such as a role grant recorded
  with too short a reason: DEPLOYMENT.md, section 12 states that no procedure for this
  case has been reviewed. Do not improvise one.
- A booking cancelled by mistake cannot be restored. The booker books again.
- Any suspicion that the audit trail was altered. The trigger stops row changes, but not
  actions by the database's owner role; whether production separates those roles is an
  open decision (roadmap S9, D10) and requires owner verification.
- Do not create, edit or cancel anything in Admin merely to test it. Every action is
  recorded permanently.

## 10. Logging, known limits and escalation

### What is logged, and where

The application logs to standard output: the terminal locally, the hosting platform's
log in production, which only the owner reads.

| Log line | Section |
|---|---|
| `Database TLS: ...` and `Google Calendar sync: on ...` or `off`, at start-up | 2 |
| `Google Calendar sync: <word> pending=... failed=... oldest_due=... last_success=...`, every 5 minutes while sync is on | 7 |
| `Google Calendar sync gave up on booking ...`, `... deferred for booking ...`, `... stopped for booking ...` | 7 |
| `Google Calendar event of booking ... was deleted in Google` | 7 |
| `Google Calendar sync worker started`, `... worker round failed` | 8 |
| `Login throttle: account limit exceeded for account key ...` | 4 |
| `Registration email could not be sent (...)` | 5 |
| Database driver errors at a failing request | 3 |

By design the logs hold no passwords, tokens, database URLs, email addresses or booking
content. Calendar lines identify a booking by its id. The throttle line contains a source
address. Treat log excerpts as internal, and remove addresses before sharing one.

### Known limits that affect operations

- **No monitoring or alerting.** The code sets up no metrics, alerts, request
  identifiers or error tracking. Problems are found by people noticing them or by
  checking health.
- **Health is coarse and per process**, and says nothing about the schema.
- **No scheduled jobs.** Expired sessions and throttle counters are cleared as a side
  effect of use.
- **Deploys and migrations are manual.**
- **Free-tier behaviour**: the service sleeps when idle and wakes slowly
  (DEPLOYMENT.md, section 1).
- **No in-application management** of employees, passwords, roles or booking policies.
- **A framework-level `500`** has a plain-text body and lacks the usual security headers.

### Escalation

| Situation | Escalate to | Bring |
|---|---|---|
| Anything that needs a production change, a log, a dashboard or a credential | Owner | The symptom, the time with its time zone, the endpoint and status code, what was already tried |
| A situation this runbook labels an operational gap | Owner. Do not act | The same, and which gap |
| A decision about policy or ownership (booking rules, onboarding, Google ownership, retention, roles) | Owner, who takes it to the supervisor | The roadmap decision number where one exists |
| A suspected security problem: an account that should not exist, an unexpected administrator, a leaked credential, signs that the audit trail changed | Owner, at once | Only what you observed. **No incident-response procedure is written for this project.** Do not attempt containment yourself |

Never include a password, token, key or database URL in a report. Identify a booking by
its id and an account by the email the person gave you.

## Operational gaps

Each item below has **no reviewed procedure** in this repository. None is to be
improvised. Each is a matter for the owner and, where a decision is needed, the
supervisor.

| Gap | What exists today | Roadmap |
|---|---|---|
| Backup and restoration of the production database | No scheduled backup is recorded. DEPLOYMENT.md, section 13 names the database host's short point-in-time window and one pre-migration branch, and warns that restoring loses later writes. REFERENCE.md describes what a procedure should cover for self-managed hosting. No restore has been written or tested | Open task |
| Incident response | Nothing written | |
| Forgotten production password | No reset in the application; unreviewed scripts and manual hashes are forbidden | D6 |
| Creating, deactivating or removing a production account | Registration, when on. Otherwise no reviewed procedure | D4, D15 |
| Retrying other people's failed calendar syncs in production | Each booker retries their own. The bulk script is local-only | D9 |
| Backfilling calendar events for older bookings | Not built | D8 |
| Permanent Google token and ownership arrangement | Renewal about every seven days by the owner | D7, D17 |
| Correcting a wrong audit entry | Not possible by design; no reviewed procedure for the short-reason case | |
| Applying migrations after `0012` to production | The reviewed helper used for `0012` is held outside the repository by the owner and migrates from `0004` only (DEPLOYMENT.md, section 5). No reviewed procedure exists for a later revision | Open question |
| Separate database roles to protect the audit trail | Not recorded as in place | S9, D10 |
| Data retention for bookings, sync rows and audit entries | No policy implemented | |
| Monitoring and alerting | None | |
| Rolling back a migration | Several downgrades refuse once data exists ([DATA_MODEL.md](DATA_MODEL.md#downgrade-restrictions)). No reviewed procedure for downgrading production. For the code alone, DEPLOYMENT.md, section 3 records that the owner redeploys the previous commit by hand | |
