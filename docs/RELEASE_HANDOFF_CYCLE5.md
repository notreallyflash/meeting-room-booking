# Atrium release handoff (cycle 5)

> **Historical record.** Kept as written on 2026-12-09. The current state, decisions and
> release history are in `docs/ATRIUM_MASTER_ROADMAP.md` and `DEPLOYMENT.md`. Where the
> text cites a `README.md` section (such as "Office Administrators"), that section has
> been in `docs/REFERENCE.md` under the same heading since 2026-12-14.
> Personal names, the production address, local profile paths and one identifying
> filename were replaced with neutral wording on 2026-12-23; nothing else in the body was
> changed.

Prepared 2026-12-09 for the pilot showcase on Thursday 2026-12-10. **This is a handoff
for review, not a deployment record.** Nothing in this cycle was staged, committed,
pushed, deployed or migrated; no real `.env`, Neon, Render, Brevo or Google service was
touched. Atrium is **not** claimed to be production-ready.

> **Superseded in part by cycle 7 (`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`).** The
> release target is now revision **0012**, not 0010: 0011 (Google Calendar
> verification window, F3) and 0012 (Office Administrator role, administrator
> cancellations, audit trail) were added. Wherever this document says `0010` as the
> target (sections 4, 5, 11, 12 and the decision table), read `0012`, and name the
> Neon branches `backup-before-0012` / `rehearsal-0012`; DEPLOYMENT.md, section 5, is
> the current procedure. Section 9 below no longer holds: administrators now exist
> (DEPLOYMENT.md, section 12). Everything else here, including the evidence labels,
> still applies.

Evidence levels used throughout (never read one as another):

| Label | Meaning |
|---|---|
| **Local** | run on this laptop (unit tests, build, lint) |
| **Disposable PG** | run against the disposable PostgreSQL 16.16 on 127.0.0.1:5434 |
| **Mocked** | external service (Brevo, Google) replaced by a fake in tests |
| **External** | verified against the real third-party service |
| **Production** | verified on the live Render service with the live Neon database |

Nothing in this release has reached **External** or **Production** yet, except the
2026-12-02 outside checks of the older deployment recorded in `DEPLOYMENT.md`.

---

## 1. Branch and HEAD

| Item | Value |
|---|---|
| Worktree | `<path-to>\atrium-g15` |
| Branch | `feat/g15-calendar-sync` |
| HEAD | `d30a775b3a608d7bb6df1699eeb5898e9e90a467` |
| Target branch | `deploy/render-neon-brevo` at `2e2b867` (= `origin/deploy/render-neon-brevo`) |
| Relationship | `merge-base = 2e2b867`; HEAD is 4 commits ahead, 0 behind (fast-forward possible) |
| Staged files | none |

Commits on HEAD not yet on the deploy branch: `2d2bc33` (rooms, room-scoped bookings,
attendee counts, demo Google sync), `96fb2d1` (Google sign-in helper), `b28c2ac` (demo
room seeding), `d30a775` (multi-room calendar UI).

## 2. Release-candidate integrity

Baseline at the start of cycle 5: 39 modified + 15 untracked files (54 entries),
`git status --porcelain` md5 `440ee69e926a26b88a6f10c253f74d80`. Cycle 5 added exactly
one file: this document. Nothing else changed.

Uncommitted work that the release must include (it is **not** in any commit yet):

* New migrations: `0009_create_calendar_sync`, `0010_rename_rooms` (untracked).
* Calendar sync G1.5: `app/calendar_sync.py`, changes to `google_calendar.py`,
  `bookings/service.py`, `api/bookings.py`, `api/health.py`, `config.py`, `main.py`,
  `models.py`.
* Room names: `app/rooms.py`, `scripts/seed_demo_rooms.py`, `render.yaml`
  (`ROOM_NAME=Classroom`).
* Operator scripts (local only): `scripts/calendar_sync_retry.py`,
  `scripts/calendar_sync_status.py`.
* Frontend: sync status display (`lib/calendarSync.ts`), accessibility and pending
  refresh, renamed rooms in tests.
* Tests for all of the above, including `tests/test_registration_journey.py`.
* Docs: `README.md`, `DEPLOYMENT.md`.

Committed migrations 0001–0008 are unchanged in the working tree (`git diff HEAD --
backend/alembic/versions/` is empty). 0009 has no committed reference to compare with;
its file was last modified 2026-12-09 08:58 and was not edited in cycle 5 (sha256 prefix
`6199ed0443016336`; 0010: `80ba20b3d6fd6fe4`). Review both in full before committing.

Cycle 4 validation of this exact tree (no code changed since):

| Check | Result | Level |
|---|---|---|
| Backend suite, 1395 collected, 5 sequential chunks | 1394 passed, 1 skipped (symlink test: Windows forbids symlinks) | Local + Disposable PG + Mocked |
| Frontend Vitest, single worker | 16 files, 337 passed | Local |
| `tsc -b`, ESLint, `vite build` | pass | Local |
| Ruff lint + format, `alembic check` | clean, no drift at 0010 | Local + Disposable PG |
| 0008 → 0009 → 0010 with 4 rooms and 8 bookings | bookings byte-identical, rooms identical except names | Disposable PG (PostgreSQL **16** only) |
| Docker image build | **not run** (memory) | — |

## 3. Integration strategy

1. The owner reviews the working tree (section 12, item R1) and commits it on
   `feat/g15-calendar-sync` as the project owner, without co-author trailers.
2. Push the branch; open a PR into `deploy/render-neon-brevo`. It fast-forwards.
3. **Do not merge until the Neon decision (section 5) is made**: the new code needs
   schema 0009+ (see "Why the order matters").
4. Separate and **not** part of this release: the main checkout
   `<path-to>\meeting-room-booking` (branch `feat/v2-multi-room-calendar`, also at
   `d30a775`) holds uncommitted Neon tooling from cycle 3 (`migrate_neon.py` retarget to
   0008, `make_neon_fingerprints.py`, `neon_fingerprints/`, `test_neon_fingerprints.py`,
   and a one-off employee password-reset helper, whose identifying filename is redacted in
   this public copy). It was not read or changed here beyond `git status`.
   Decide whether it is retargeted to 0010 and committed before, or discarded in favour
   of the manual procedure in section 5.

**Which Render branch deploys:** `render.yaml` names none; it is set on the Render
service. The owner must confirm in the dashboard (Settings → Build & Deploy → Branch) that it
is `deploy/render-neon-brevo`, and note which commit the current live deploy was built
from (Events tab). Unknown from here.

**Why the order matters.** The new code reads `calendar_sync` for every My bookings
list (`calendar_sync.states`), even with Google sync off, and creates bookings with a
`room_id`. Deployed onto a schema below 0009, My bookings answers 500. Migrate first,
then deploy. The older code (`2e2b867`, written for 0004) running briefly on a 0010
schema is expected to work (`bookings.room_id` defaults to the HQ room; the overlap
constraint is per room) but this was **never tested**: suspend the service or keep that
window short.

## 4. Migration chain and the production revision

```
0001 employees, auth_sessions        0006 rooms (HQ room seeded)
0002 bookings (+ exclusion)          0007 bookings.room_id, attendee_count
0003 revoke sessions on deactivation 0008 room-scoped overlap constraint
0004 login_throttles                 0009 calendar_sync (G1.5)
0005 btree_gist (if absent)          0010 room names (Classroom, Meeting Room, Workspace)
```

Release target: **0010**. No command runs migrations automatically: `render.yaml` has no
pre-deploy command and the API does not check the revision at start-up. Migrations are a
manual step run by the owner from the laptop.

**Neon's current revision is unknown.** `DEPLOYMENT.md` section 5 was written for 0004
and the 2026-12-02 checks saw `relation`/TLS errors, so the schema may be empty, at 0004,
or partly created. The owner must read it, read-only, in the Neon console SQL editor:

```sql
BEGIN READ ONLY;
SHOW server_version;                                   -- expect 18.7
SELECT current_user,
       has_database_privilege(current_database(), 'CREATE') AS can_create_ext,
       has_schema_privilege('public', 'CREATE')            AS can_create_tables;
SELECT to_regclass('public.alembic_version') AS has_alembic;
SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' ORDER BY 1;
SELECT extname, extversion FROM pg_extension ORDER BY 1;
-- only if has_alembic is not null:
SELECT version_num FROM alembic_version;
-- only if those tables exist (counts only, no personal data):
SELECT (SELECT count(*) FROM employees) AS employees,
       (SELECT count(*) FROM bookings)  AS bookings;
ROLLBACK;
```

Record the answers; they decide the case in section 5.

## 5. Neon preflight and migration procedure

**Case A: empty database** (no tables). `alembic upgrade head` creates 0001–0010.
**Case B: `version_num = 0004`** with the four expected tables. `alembic upgrade 0010`
applies 0005–0010.
**Case C: anything else** (another revision, tables without `alembic_version`, unknown
tables). **Stop**; nothing in this handoff covers it.

Requirements in A and B: PostgreSQL 18 with `btree_gist` available (0005 installs it,
needing CREATE on the database); the migrating role owns `bookings` (0007/0008 alter it);
`can_create_tables` true.

**Gate G1: PostgreSQL 18.7 rehearsal.** Every migration test so far ran on PostgreSQL 16.16.
The lowest-risk genuine 18.7 rehearsal needs no local container: a **Neon branch** (a
copy-on-write copy of the production database, same server version and same data):

1. Neon console → Branches → Create branch from `main`, name `rehearsal-0010`
   (and a second, `backup-before-0010`, kept untouched as a restore point).
2. Run the commands below against the **rehearsal branch's** direct URL.
3. Smoke-test it (optionally point a local API at it), then delete the rehearsal branch.

Commands (Windows PowerShell 5.1, from the release checkout's `backend\`, using the
existing venv). The URL is entered hidden and never saved:

```powershell
$py = "<path-to>\meeting-room-booking\backend\.venv\Scripts"
$env:PGSSLROOTCERT = (& "$py\python" -c "import certifi; print(certifi.where())")
Test-Path $env:PGSSLROOTCERT                                    # expect True
$s = Read-Host "Neon DIRECT URL (postgresql+asyncpg://...?ssl=verify-full)" -AsSecureString
$env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
& "$py\alembic" current          # proves TLS; must show the revision read in section 4
& "$py\alembic" heads            # expect: 0010 (head)
& "$py\alembic" upgrade 0010     # Case A: same command (creates everything)
& "$py\alembic" current          # expect: 0010 (head)
Remove-Item Env:DATABASE_URL, Env:PGSSLROOTCERT; Remove-Variable s
```

Notes:
* The app's settings load `backend\.env` for the other required values; `DATABASE_URL`
  from the environment takes precedence. Run where that `.env` exists (the main
  checkout) or set the required non-secret values (e.g. `ROOM_NAME`) in the session.
* Alembic runs the whole upgrade in one transaction: a failure leaves the schema as it
  was. 0010 logs one line per room (renamed / absent / already named / left as is).
* The committed `scripts/migrate_neon.py` accepts **only an empty** 18.7 database and
  compares against the old `migrate_neon_expected.json` (0004 era). Do not use it for
  0010 unless it is retargeted and a 0010 fingerprint is generated on 18.7.
* After the rehearsal passes: repeat on `main` (production), with the service
  suspended or idle, then deploy (section 6).

Verify after migrating (read-only):

```sql
BEGIN READ ONLY;
SELECT version_num FROM alembic_version;                              -- 0010
SELECT id, name, capacity, array_length(amenities, 1) FROM rooms ORDER BY id;
SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_calendar_sync_due';
SELECT count(*) FROM calendar_sync;                                   -- 0
ROLLBACK;
```

## 6. Render configuration checklist

From `render.yaml` and `DEPLOYMENT.md` section 2 (names only; values in the dashboard):

| Variable | Pilot value | Required? |
|---|---|---|
| `DATABASE_URL` | Neon **direct** URL, `postgresql+asyncpg://…?ssl=verify-full` | yes (secret) |
| `PGSSLROOTCERT` | `/etc/ssl/certs/ca-certificates.crt` | yes |
| `CORS_ORIGINS`, `APP_BASE_URL` | exactly the service origin, e.g. `https://<service>.onrender.com` | yes |
| `SESSION_COOKIE_SECURE` / `API_DOCS_ENABLED` / `HSTS_SECONDS` | `true` / `false` / `31536000` | yes |
| `LOGIN_THROTTLE_HASH_SECRET`, `REGISTRATION_TOKEN_SECRET` | generated by Render | yes |
| `LOGIN_HASH_CONCURRENCY` / `LOGIN_HASH_QUEUE` | `2` / `8` | yes |
| `ROOM_NAME` | `Classroom` (required; display label of the HQ room, matches 0010) | yes |
| `OFFICE_TIMEZONE` / `SLOT_MINUTES` | `Asia/Kuwait` / `30` | yes |
| `REGISTRATION_ENABLED` | `false` until section 7 passes | yes |
| `MAIL_PROVIDER` | `brevo` | with registration |
| `BREVO_API_KEY`, `MAIL_FROM` | from Brevo; verified sender | with registration (secret) |
| `REGISTRATION_EMAIL_DOMAINS` | the organisation's domain, e.g. `example.org` | strongly recommended |
| `MAIL_REPLY_TO` | optional | no |
| `CLIENT_IP_HEADER` | unset; `cf-connecting-ip` only after `DEPLOYMENT.md` §3 checks | no |
| `FORWARDED_ALLOW_IPS`, `TRUSTED_PROXIES` | **leave unset** | no |
| `GOOGLE_CALENDAR_ID`, `GOOGLE_OAUTH_CLIENT_FILE`, `GOOGLE_OAUTH_REFRESH_TOKEN` | **leave all unset** (sync off) | no |
| Secret File | none needed for the pilot (only the Google OAuth client JSON, if sync is ever enabled) | no |

Matches the app (checked by reading the code): Docker builds the Vite bundle and serves
it from FastAPI; uvicorn runs one worker with `--proxy-headers`; the health check path
is `/api/v1/health/live` (no database); `/api/v1/health` reports
`database` and `calendar_sync` (`off` with Google unset); shutdown drains the sync
worker. The start-up refuses a partial `GOOGLE_*` set, registration without its mail
settings, and an insecure `DATABASE_URL`.

Not verified: the Docker build itself (not run this cycle), start-up on Render, and
that migrations are not expected from a Render pre-deploy command (they are manual).

## 7. Brevo verification and registration activation

Registration is complete and safe by design; it is **off** only by setting
(`REGISTRATION_ENABLED=false`, the default and the `render.yaml` value). While off,
`/auth/register*` answer 404 and Sign in shows no Sign up link.

Safeguards confirmed in code and tests (Local + Disposable PG + Mocked mail):
email verification is mandatory (no account until the link is used); requests accept
only `full_name` and `email` and refuse any other field (an `is_admin` field gets 422);
the account is an ordinary active employee; not signed in automatically; Argon2id;
server-side sessions; per-IP and per-address rate limits; the same answer for every
address on an allowed domain. `REGISTRATION_EMAIL_DOMAINS` is **enforced in the backend**
(`app/auth/registration.py: domain_allowed`, called in `POST /auth/register`; exact
domain match, configured values lower-cased; tested by
`test_an_optional_domain_allowlist_is_enforced`). **Correction (cycle 6):** a refused
domain does **not** get the neutral answer: it gets 422 "Use an email address at
<allowed domains>" and no email is sent. This reveals the allowed domains, never whether
an account exists, and is checked before rate limiting (nothing is sent either way).

Procedure (the owner, Brevo and Render dashboards; no credential leaves them):

1. Brevo: verify the sender address; create an API key; set it in Render as
   `BREVO_API_KEY` (never in a file, chat or ticket). Set `MAIL_FROM`.
2. Set `REGISTRATION_EMAIL_DOMAINS` to the organisation's domain.
3. Follow `DEPLOYMENT.md` section 7 ("Mandatory test of the actual link"): with
   registration on, register a **test mailbox you control on the organisation's
   domain**; confirm the email arrives (inbox, not quarantine), the link opens
   `/register/complete` on `APP_BASE_URL`, and finishing creates the account. Brevo's
   free plan rewrites links for click tracking; the token must survive that.
4. Check Render's log for `Registration email could not be sent (...)` (never contains
   the address) and Brevo's transactional log for delivery status.
5. If delivery fails, set `REGISTRATION_ENABLED=false` again; accounts for the pilot can
   be created later without weakening verification.

This sends real email: it needs the owner's explicit go-ahead. Not done.

## 8. Employee pilot smoke test (after deploy)

1. `GET /api/v1/health/live` → 200; `GET /api/v1/health` → `database: ok`,
   `calendar_sync: off`.
2. Sign up with an allowed-domain test mailbox → same neutral answer; email arrives.
3. Sign up with an outside domain → 422 naming the allowed domain; **no** email.
4. Finish via the link; you land on Sign in, not signed in.
5. Sign in; reload the page: still signed in.
6. Schedule shows Classroom, Huddle Room, Meeting Room, Workspace (if the demo rooms were
   seeded on Neon; otherwise only Classroom, whose capacity is unknown until set).
7. Book a free slot; it appears in My bookings and the schedule. A second account cannot
   book the same room and time.
8. Cancel it; the slot is free again.
9. Sign out; the back button does not show bookings; sign in again works.
10. Five wrong passwords → throttled answer, not 500.
11. Render events: no restarts; log shows `Google Calendar sync: off`.

## 9. Administrators: limitations and interim plan

> **Cycle 7: no longer current.** The Office Administrator role, Admin API, Admin
> screens and audit trail are implemented (README, "Office Administrators";
> DEPLOYMENT.md, section 12). Kept below as the cycle 5 record.

**Atrium has no administrator role, no admin UI, no admin API and no role enforcement.**
Every account, including any created by the owner, is an ordinary employee.

Employees can: browse rooms and availability, book, view their own bookings, cancel
their own bookings. Nobody can, in the app: edit rooms, see others' bookings, cancel on
someone's behalf, view utilisation or change policies.

Designed (not implemented; see `release-candidate-cycle4.md`, section A): migration 0011
adds `employees.role` (`employee`/`admin`, default `employee`), `bookings.cancelled_by`
and `cancel_reason`, and an insert-only `admin_audit`; a single `require_admin`
dependency reading the role from the session's employee row on every request;
`/api/v1/admin` routes for rooms, all bookings, cancel with reason, utilisation.

Interim (until 0011 is approved and shipped), all by the owner in the Neon console, each
statement reviewed before it runs, never over HTTP, no bootstrap endpoint, no default
or hard-coded credentials:

* Room change: one `UPDATE rooms … WHERE id = '<fixed id>' RETURNING *` in a
  transaction; check exactly one row returned, then `COMMIT`, else `ROLLBACK`.
* Cancelling a booking for someone: ask the booker to cancel it; if impossible, an
  `UPDATE bookings SET status = 'cancelled' WHERE id = '<id>' AND status = 'confirmed'
  RETURNING id` with the same one-row check. There is no audit table yet: record who,
  when and why in the pilot log kept by the owner.

Provisioning once 0011 exists (design only; must not be run before):
1. The person registers normally (own password).
2. `BEGIN; UPDATE employees SET role='admin' WHERE lower(email)=lower('<address>') AND
   is_active RETURNING id;` → exactly one row, else `ROLLBACK`.
3. In the same transaction, insert one `admin_audit` row (`action='role.grant'`,
   actor and target = that id, reason). `COMMIT`.
4. Reverse with `role='employee'` and `action='role.revoke'`; takes effect on the next
   request because the role is never cached.

## 10. Google Calendar

Pilot setting: **off** (all three `GOOGLE_*` unset). Then no worker runs, no Google call
is made, bookings show `calendar_sync: "disabled"`, and registration, sign-in, booking
and cancellation work (covered by the backend suite, which runs with sync off).

If enabled later (requires real OAuth verification first, none done):
* **F3 not implemented:** a create whose answer was lost (timeout, 5xx) and whose booking
  is then cancelled can leave an event in Google. Design and diff ready, awaiting
  approval (needs migration 0011).
* **F2 not implemented:** an event deleted by hand in Google is not restored.
* Existing events keep old room names as location until re-synced.
* Retry and status scripts are local-only; no production path is approved.

## 11. Rollback and recovery

| Situation | Action |
|---|---|
| New deploy misbehaves, schema fine | Render → Events → roll back to the previous deploy. The old code on a 0010 schema is expected to work but is **untested**; prefer a fix-forward if bookings are affected. |
| Migration fails | Nothing to undo: one transaction. Read the error, keep the old deploy running. |
| 0010 must be undone | `alembic downgrade 0009` renames the three rooms back (refuses if an old name is taken). Safe. |
| 0009 must be undone | `alembic downgrade 0008` refuses while any sync work is pending/failed; with sync off the table is empty and it succeeds. |
| Below 0008 | Refused once a second room or a room-specific booking exists. Use the Neon restore point instead. |
| Data damaged | Neon → Branches → restore `main` from `backup-before-0010` (or point-in-time within the plan's history window; check the window in the console before starting). |
| Registration abused | `REGISTRATION_ENABLED=false` and redeploy (restart); to invalidate all outstanding links, rotate `REGISTRATION_TOKEN_SECRET`. |

## 12. Remaining blockers

| # | Item | Status |
|---|---|---|
| R1 | Review the 54 uncommitted entries (esp. 0009, 0010 in full); commit as the project owner; push; PR | **Ready for the owner's action** |
| R2 | Read Neon's actual revision and tables (section 4 SQL) | **Ready for the owner's action** |
| R3 | PostgreSQL 18.7 rehearsal of the migration on a Neon branch (gate G1) | **Needs external verification** |
| R4 | Migrate production Neon to 0010 | **Ready for the owner's action** (after R2, R3) |
| R5 | Confirm Render's deploy branch and the live deploy's commit | **Ready for the owner's action** |
| R6 | Docker image build and start-up | **Needs external verification** (build on Render, or locally when memory allows) |
| R7 | Render env set as section 6 (`ROOM_NAME=Classroom`, Google unset) | **Ready for the owner's action** |
| R8 | Brevo delivery to an organisation inbox; then registration on | **Needs external verification** |
| R9 | Client IP header checks (`DEPLOYMENT.md` §3) | **Needs external verification** |
| R10 | Administrator role, screens, audit (0011) | **Not implemented** |
| R11 | F3 (late events after cancellation), F2 (hand-deleted events) | **Not implemented** |
| R12 | Focus Room rename (physical suitability unverified) | **Not implemented** (patch kept unapplied) |
| R13 | `DEPLOYMENT.md` section 5 still says "expect: 0004 (head)"; superseded by section 5 here | **Ready for the owner's action** (doc fix) |
| V1 | Backend 1394 passed / 1 skipped; frontend 337; tsc, ESLint, build | **Verified** (Local + Disposable PG + Mocked) |
| V2 | 0008→0010 preserves room IDs, fields and bookings | **Verified** (Disposable PG, PostgreSQL 16 only) |
| V3 | Seed script pinned to 5433 / `booking` / 0008 | **Verified** (Local, tests) |
| V4 | Registration journey incl. domain allowlist, role-field refusal | **Verified** (Disposable PG + Mocked mail) |
| V5 | Google unset does not affect employee flows | **Verified** (Disposable PG; suite runs with sync off) |

## Decision table

| Release item | Status | Who must act | Evidence / blocker |
|---|---|---|---|
| Code review and commit | Ready | Owner | 54 entries uncommitted; tests green locally |
| Push and PR to `deploy/render-neon-brevo` | Ready | Owner | fast-forward from `2e2b867` |
| Neon revision known | Blocked | Owner | read-only SQL, section 4 |
| Migration rehearsal on 18.7 | Blocked | Owner | Neon branch, section 5; only PG 16 tested |
| Production migration to 0010 | Blocked on the two above | Owner | one transaction; restore branch first |
| Docker build / Render start-up | Unverified | Owner (Render) | not run this cycle |
| Render environment | Ready | Owner | section 6 table |
| Employee sign-in and booking | Ready to deploy | — | Local + Disposable PG; not External |
| Self-registration | Off until Brevo verified | Owner | Mocked mail only; domain allowlist enforced |
| Administrator | Not implemented | Owner (approve 0011) | owner SQL interim, section 9 |
| Google Calendar sync | Off for the pilot | — | OAuth unverified; F2/F3 open |
| Production readiness | **Not claimed** | — | R2–R9 outstanding |
