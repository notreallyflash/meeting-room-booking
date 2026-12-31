# Atrium final release code review (cycle 6)

> **Historical record.** Kept as written on 2026-12-09. The current state, decisions and
> release history are in `docs/ATRIUM_MASTER_ROADMAP.md` and `DEPLOYMENT.md`. Counts,
> line numbers and file lists below describe the tree reviewed that day. Where the text
> cites a `README.md` section, that section has been in `docs/REFERENCE.md` under the same
> heading since 2026-12-14.
> Personal names, the production address and local profile paths were replaced with
> neutral wording on 2026-12-23; nothing else in the body was changed.

Reviewed 2026-12-09, before the owner's own review. Nothing was staged, committed, pushed,
merged, deployed or migrated. No Neon, Render, Brevo or Google service and no real
`.env` was accessed. Ports 5432, 5433 and 8100 were not touched.

> **Cycle 7 supersedes parts of this review** (`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`):
> the head is now **0012** (new 0011 and 0012; 0009 and 0010 unchanged), so the
> deployment target, the "no drift at 0010" result and the per-state table in section 7
> are superseded by DEPLOYMENT.md, section 5. The Office Administrator features this
> review lists as missing now exist. The answer to "safe to commit" must be given
> again for the cycle 7 tree; this review covered the cycle 6 tree only.

Labels: **Verified** (checked in code and, where stated, by tests on this laptop or the
disposable PostgreSQL 16.16 on 5434), **Concern requiring review**, **External
verification required**, **Not implemented**. Nothing below is verified against a real
external service or in production.

## 1. Git relationship and change inventory

| Item | Value |
|---|---|
| Branch / HEAD | `feat/g15-calendar-sync` / `d30a775` |
| Target | `deploy/render-neon-brevo` / `2e2b867` (equals `origin/deploy/render-neon-brevo`) |
| Relationship | merge-base `2e2b867`; 4 ahead, 0 behind; fast-forward possible (**Verified**) |
| Staged | none (**Verified**) |
| `git diff --check` | no whitespace errors (**Verified**) |
| Line endings | no line-ending-only changes (`--numstat` equal with `--ignore-cr-at-eol`); the "LF will be replaced by CRLF" warnings are `core.autocrlf=true` working-copy notices, the repository stays LF (**Verified**) |

Commits on HEAD and not on the target (all authored by the project owner, no co-author
trailers, **Verified**):

| Commit | Content |
|---|---|
| `2d2bc33` | rooms, room-scoped bookings, attendee counts, demo Google Calendar sync; migrations 0005 to 0008 |
| `96fb2d1` | one-time Google Calendar sign-in helper |
| `b28c2ac` | demo room seeding for the local database |
| `d30a775` | Atrium Clay & Linen multi-room calendar, Day and Week views |

## 2. Committed versus uncommitted

**The four commits do not contain the release.** Still only in the working tree:

* 39 modified tracked files (1261+, 432−): API (`bookings`, `health`), `bookings/service`,
  `config`, `google_calendar`, `main`, `models`, `rooms`, scripts (`google_connect`,
  `seed_demo_rooms`), 12 backend test files, 17 frontend files, `README.md`,
  `DEPLOYMENT.md`, `render.yaml`.
* 17 untracked files: migrations **0009** and **0010**; `app/calendar_sync.py`;
  `scripts/calendar_sync_retry.py`, `scripts/calendar_sync_status.py`; 8 backend test
  files (`sync_worker_process.py`, `test_calendar_sync_{migration,monitoring,retry,
  state,status}.py`, `test_registration_journey.py`, `test_room_rename_migration.py`);
  `frontend/src/lib/calendarSync.ts`, `frontend/src/test/calendarSync.test.tsx`;
  `docs/RELEASE_HANDOFF_CYCLE5.md` and this file.

Ignored files: `.env` (root, never read), caches, `__pycache__`, `frontend/dist`. None is
needed for the release: the Docker image builds the frontend itself (**Verified** by
reading the Dockerfile). No stray generated or temporary files are untracked; no
secret-shaped strings in the change set (the one match is a test fixture with
`"client_secret": "s"`) (**Verified**).

`git add` must name the untracked files explicitly or use `git add -A` after checking
`git status`: a plain `git commit -a` would **omit every new file, including both
migrations**.

## 3. Migration 0009 review and provenance

File `backend/alembic/versions/20261208_2100_0009_create_calendar_sync.py`, 4516 bytes,
sha256 `6199ed04430163365c4ee09c791c497887220c61f1708c96e487db1976dbb9d3`, git blob
`e4f33772e49919700699fba946647c5f2d670bae`. Matches the cycle 5 fingerprint prefix
`6199ed0443016336` (**Verified**).

Provenance search (read-only): not in any commit on any branch, not in the other
worktree (`<path-to>\meeting-room-booking`), no stash. The only other copies are the
assistant's own scratch copies (earliest 2026-12-09 09:02, after the file's 08:58
modification), all byte-identical.

* **Concern requiring review:** there is no committed or independent baseline. What can
  be shown is that the file has not changed since 08:58 on 2026-12-09 and that it
  agrees with the model and the tests; not who wrote which earlier version. It has
  only ever been applied to the disposable databases (Neon never ran it). The owner should
  read it in full before committing; it is 103 lines.

Content (**Verified**, by reading and against the live disposable schema): one table,
`calendar_sync`, PK = FK `booking_id → bookings.id ON DELETE RESTRICT`; checks on
`desired`, `state`, `revision >= 1`, `attempts >= 0`, lease token and expiry both set
or both null, `last_error` ≤ 300 chars; partial index `ix_calendar_sync_due
(next_attempt_at) WHERE state = 'pending' OR lease_expires_at IS NOT NULL`. These match
`CalendarSyncRecord` in `app/models.py` constraint by constraint, and `alembic check`
reports no drift. No existing table is altered. Tests: adds only this table; the
worker's claim uses the index (EXPLAIN); refuses inconsistent rows; RESTRICT; downgrade
refused while work is pending or failed; downgrade and re-upgrade once synced.

* **Concern requiring review (low):** the downgrade counts unfinished rows and then drops
  the table without first locking it, so a row written by a still-running app between
  the two could be lost. Downgrades are run with the app stopped; worth a
  `LOCK TABLE calendar_sync IN EXCLUSIVE MODE` before the count in a later change. Not
  changed here (0009 is not to be modified without approval).

## 4. Migration 0010 review

(**Verified** by reading, 16 tests, and the cycle 4 rehearsal 0008 → 0010 with four rooms
and eight bookings, on PostgreSQL 16.)

* Renames by fixed id, name only: `…0001` HQ Meeting Room → Classroom, `…0002`
  Boardroom → Meeting Room, `…0003` Collaboration Room → Workspace. `…0004` Huddle
  Room is not in the list and is never touched.
* Only a row still carrying its exact old name is renamed; absent, already renamed, or
  renamed by hand is left alone and logged per room.
* Collision: refuses, changing nothing, if a new name is used by another room
  (case-insensitive, as `uq_rooms_lower_name`). The three new names are distinct from
  the old ones, so the sequence cannot collide with itself.
* Integrity: count and md5 of every other rooms column, and of every bookings row,
  before and after; aborts on any difference. Bookings reference rooms by id and are
  not touched.
* Locks: `rooms` SHARE ROW EXCLUSIVE, then `bookings` SHARE, for the transaction. A
  booking insert in flight (ROW EXCLUSIVE on bookings, row-level key share on rooms)
  is waited for, not failed; tested. No lock timeout: behind a long transaction the
  migration waits.
* Downgrade: the reverse renames, refusing if an old name is taken; tested down to
  0005 and back.
* **Concern requiring review (cosmetic):** a code comment says the app can be serving
  "while migrations run (Render's pre-deploy step)". There is no pre-deploy step (free
  plan; migrations are manual). The lock reasoning still holds for a manual migration
  with the old deploy running. Comment only.
* Seed script: `LOCAL = Expected(host="127.0.0.1", port=5433, database="booking",
  server_major=16, revision="0008")`; its tests target the disposable database at
  `TEST_DB_REVISION = "0010"`, and a test asserts the two differ (**Verified**).

## 5. Authentication and registration (implementation, not only tests)

| Property | Where | Status |
|---|---|---|
| Email verification mandatory | `/auth/register` only emails a signed link; the account is created in `/auth/register/complete` from a valid token; no other path creates an employee | **Verified** |
| Token | HMAC-SHA256 over email, name, purpose, expiry (`REGISTRATION_TOKEN_SECRET`); in the URL fragment; expired, tampered and used links refused | **Verified** |
| Domain restriction | `domain_allowed()` in `POST /auth/register`; exact domain match; configured domains lower-cased and validated | **Verified** |
| Non-enumeration | same 202 answer for new and existing addresses; email chosen after the answer; rate limits counted before lookup | **Verified** |
| Domain refusal answer | 422 "Use an email address at …": reveals the allowed domains (not accounts). The cycle 5 handoff said "same answer"; **corrected** | **Verified** |
| Rate limiting | per IP (`REGISTRATION_MAX_PER_IP`) and per address (`…_PER_EMAIL`) per window, before lookup; login throttling separate | **Verified** |
| Argon2id | `argon2-cffi` `PasswordHasher()` defaults (Argon2id); hashing behind a concurrency gate | **Verified** |
| Sessions | `secrets.token_urlsafe(32)`; only its SHA-256 stored; expiry checked; employee must be active; logout deletes the server row | **Verified** |
| Cookie | `HttpOnly`, `Secure` (setting, default true; refused off except locally), `SameSite=Lax`, `max_age` = session hours (default 12) | **Verified** |
| Roles | there is **no** role column; request models forbid unknown fields (`role`, `is_admin`, `is_active`, `password`, `id` → 422, tested) | **Verified** |
| Not signed in automatically | completion returns 201 without a cookie | **Verified** |
| Start-up guard | `REGISTRATION_ENABLED=true` without token secret, `APP_BASE_URL`, mail settings → API refuses to start | **Verified** |
| Real Brevo delivery, link rewriting | | **External verification required** |

Documentation of the required settings is consistent across `README.md`,
`DEPLOYMENT.md` section 2, `render.yaml` and the handoff (**Verified**).

## 6. Calendar sync

(**Verified** by reading `app/calendar_sync.py`, `app/google_calendar.py`,
`app/bookings/service.py`, `app/main.py`, and the backend suite with Google mocked.)

* Intent is transactional: `mark_present` / `mark_absent` run in the booking's own
  transaction, only when sync is enabled.
* Claiming: `UPDATE … FROM (SELECT … FOR UPDATE SKIP LOCKED LIMIT n)` over the partial
  index; 180 s leases; an expired lease is taken over.
* Stale results: outcomes are written only while holding the lease (`WHERE
  lease_token = mine`, `FOR UPDATE`) and only for the same revision; otherwise the row
  goes back to pending and the worker is woken.
* Manual retry and the retry CLI bump the revision, reset attempts, keep a running
  attempt from overwriting the fresh start.
* Backoff with jitter; `MAX_ATTEMPTS` 8; permanent errors fail at once.
* Token cache: per (client file, refresh token) key; one refresh at a time per key with
  a bounded wait.
* Shutdown: the worker is cancelled, in-flight request-path attempts are drained; an
  attempt cut off is retaken after its lease expires.
* Health: `calendar_sync` `off|ok|degraded` from cached worker measurements; no query.
* Scripts: retry (dry run default, `--apply`, ≤ 500, SKIP LOCKED) and status
  (read-only); both refuse non-loopback hosts and port 5432, so they cannot reach Neon.
* With Google unset: no worker, no Google call, bookings show `disabled`; employee
  flows unaffected.

Outstanding:

* **Not implemented: F3.** A create whose answer was lost, followed by a cancellation,
  can leave an event in Google.
* **Not implemented: F2.** Events deleted by hand in Google are not restored.
* **Concern requiring review:** bookings made while sync is off get no sync row, so
  turning sync on later does not create their events (cancellations of them do request
  a harmless delete). No backfill exists.
* **External verification required:** OAuth with the real Google account; none done.

## 7. Render and Neon

Render (**Verified by reading only**; not a readiness claim):

* Dockerfile: Node 22 stage runs `npm ci` and `npm run build` (tsc + Vite); Python 3.13
  stage installs the app with constraints; runtime runs as a non-root `app` user,
  copies Alembic files, serves the built frontend via `FRONTEND_DIST_DIR` (checked at
  start-up for `index.html`); uvicorn, one worker, `--proxy-headers`.
* `render.yaml`: health check `/api/v1/health/live` (no database); `ROOM_NAME=Classroom`
  (required; display label of the HQ room, matching 0010); registration off; Google
  variables `sync: false` (unset = off; a partial set refuses start-up); secrets
  generated or entered in the dashboard; no Secret File needed unless Google is enabled
  (`/etc/secrets/<name>.json`).
* No migration runs on Render and the API does not check the revision.
* **External verification required:** the Docker build (not run here: about 0.9 GB of
  free memory), start-up on Render, and which branch and commit Render deploys.

Neon route (re-read of the cycle 5 handoff; **Verified** as a procedure, **External
verification required** to run):

| Starting state | Outcome of the documented procedure |
|---|---|
| Empty | `alembic upgrade 0010` creates 0001 to 0010 in one transaction. Covered. |
| 0004 (four tables) | `alembic upgrade 0010` applies 0005 to 0010; needs CREATE on the database for `btree_gist` and ownership of `bookings`. Covered. |
| 0009 | Only the renames. Covered (DEPLOYMENT.md now says so; the cycle 5 handoff did not list it). |
| 0010 | Nothing to do. Covered. |
| 0005 to 0008 | Upgradable, but unexplained on Neon: stop and investigate. |
| Unknown / unexpected | Stop. **Not covered.** |

Confirmed: the committed `migrate_neon.py` must not be used for 0010 (empty-only, and
its reference fingerprint is the 0004 schema: no `rooms`, no `calendar_sync`); the
revision must be read first; a Neon branch rehearsal precedes production; migration
precedes the deploy (My bookings reads `calendar_sync`). Every migration from 0005 on is
tested on PostgreSQL 16 only.

## 8. Documentation corrections made in this cycle

`DEPLOYMENT.md` (CRLF kept; 5 edits, full diff in the cycle 6 report):

1. Versions note: the 18.7 verification covered the chain up to 0004; 0005 to 0010 are
   PostgreSQL 16 only; "needs no extension" corrected (0005 installs `btree_gist`).
2. Section 5 rewritten: "Creating the schema … expect: 0004 (head)" → "Migrating the
   schema on Neon to 0010": read the state first, per-state table, Neon branch
   rehearsal, hidden URL prompt (`-AsSecureString`; the old `Read-Host` echoed the URL),
   `alembic upgrade 0010`, do not use `migrate_neon.py`.
3. Section 5: schema contents at 0010, read-only check, rollback.
4. Section 6 (optional data copy): bookings now reference rooms; a booking in a local
   room absent on Neon makes the restore fail; local and Neon revisions differ.
5. Section 6 check: `alembic_version` expected 0010, not "the same head as locally".

`docs/RELEASE_HANDOFF_CYCLE5.md`: domain refusal is a 422 naming the allowed domains,
not the neutral answer (two places).

Checked and left as they are: `README.md` (room names, migration table to 0010,
registration section), `DEPLOYMENT.md` section 11 (Google), section 2 (variables),
the dated 2026-12-02 status block (history, labelled with its date).

## 9. Test evidence

| Evidence | Result | When |
|---|---|---|
| Backend suite, 1395 collected, 5 chunks | 1394 passed, 1 skipped | cycle 4, same code |
| Frontend Vitest | 337 passed | cycle 4, same code |
| `tsc -b`, ESLint, Vite build | pass | cycle 4, same code |
| `test_deployment.py`, `test_registration.py`, `test_registration_journey.py` | 129 passed, 1 skipped (symlinks) | **cycle 6, after the doc edits** |
| `alembic check` | no drift at 0010 | cycle 4 |
| Docker build | not run | — |

No application code changed in cycle 6; only `DEPLOYMENT.md` and the two docs.

## 10. Known limitations

* **Not implemented:** administrator role, screens, endpoints, audit (0011 designed only);
  F2; F3; Focus Room rename; sync backfill.
* **External verification required:** Neon's current revision; PostgreSQL 18.7 run of
  0005 to 0010; Docker build and Render start-up; Brevo delivery; client IP header;
  Google OAuth.
* Operator scripts are local-only.
* The old deploy running on a 0010 schema is expected to work but untested.

## 11. Files needing the owner's special attention

1. `backend/alembic/versions/20261208_2100_0009_create_calendar_sync.py`: no baseline;
   read in full.
2. `backend/alembic/versions/20261209_1000_0010_rename_rooms.py`: the rename list and
   the pre-deploy comment.
3. `backend/app/calendar_sync.py`: new, 588 lines; leases and revisions.
4. `backend/app/api/bookings.py`, `backend/app/bookings/service.py`: booking writes now
   also write sync state.
5. `render.yaml`: `ROOM_NAME=Classroom`, registration off, Google unset.
6. `DEPLOYMENT.md` section 5: the procedure you will run.
7. `backend/scripts/calendar_sync_retry.py`: the only script that writes.

## 12. Recommended commit and integration sequence

1. Read the files in section 11; `git status`; `git diff` of the modified files.
2. Stage explicitly (`git add -A` after reading `git status`, or by path); confirm both
   migrations and `app/calendar_sync.py` are staged and `.env` is not.
3. Commit as the project owner, no co-author trailers. One commit, or split: (a) G1.5 sync
   + 0009, (b) 0010 room names, (c) operator scripts and monitoring, (d) docs.
4. Run the backend and frontend suites once more on the committed tree if memory allows.
5. Push `feat/g15-calendar-sync`; PR into `deploy/render-neon-brevo` (fast-forward).
   **Do not merge** until Neon's revision is read and the branch rehearsal has passed,
   if Render auto- or manually deploys from that branch.
6. Then follow `DEPLOYMENT.md` section 5 and the handoff.
