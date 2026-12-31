# Atrium full product completion (cycle 7, validated in cycle 7B)

> **Historical record.** Kept as written on 2026-12-09. The current state, decisions and
> release history are in `docs/ATRIUM_MASTER_ROADMAP.md` and `DEPLOYMENT.md`. Test counts
> below are those of that day: for example, `backend/tests/test_admin_provisioning_sql.py`
> is given as 4 tests and now holds 6, all of which CI requires
> (`.github/workflows/ci.yml`). Where the text cites a `README.md` section (such as
> "Database roles and privileges"), that section has been in `docs/REFERENCE.md` under the
> same heading since 2026-12-14.
> Personal names, the production address and local profile paths were replaced with
> neutral wording on 2026-12-23; nothing else in the body was changed.

Prepared 2026-12-09 on branch `feat/g15-calendar-sync` (HEAD `d30a775`, unchanged; no
remote branch). **Nothing was staged, committed, pushed, merged or deployed.** No real
`.env`, Neon, Render, Brevo or Google service was touched; no email was sent; no Google
API was called. Ports 5432, 5433 and 8100 were not touched; no container was created,
stopped or replaced. The only database written was the disposable PostgreSQL 16.16 on
127.0.0.1:5434 (marker `atrium-disposable-g15`); its test database was left at 0012 with
only the HQ room, and its development database `atrium_g15` stays at 0010. The main
repository `<path-to>\meeting-room-booking` is unchanged (status hash
`5c6d3923d398fb57232e5a7167f80314`). The tree holds 80 uncommitted entries, none staged.

Labels used for every claim (never read one as another):

| Label | Meaning |
|---|---|
| **[code]** | Verified in code by reading it |
| **[local]** | Tested locally (unit tests, type check, lint, build on this laptop) |
| **[disposable PG]** | Tested on the disposable PostgreSQL 16.16 |
| **[mocked]** | Mocked external integration (Google or Brevo replaced by a fake) |
| **[external]** | Real external verification |
| **[not implemented]** | Not implemented |

**Nothing from cycle 7 has real external verification.** History: the first cycle 7
backend run was stopped by the system for low memory in chunk 4 of 5; cycle 7B reran the
whole suite from scratch in ten small foreground groups (section 2). Superseding notes
were added to `docs/RELEASE_HANDOFF_CYCLE5.md` and
`docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md`; their bodies are kept as historical records.

## 1. Feature inventory

### Office Administrator

| Feature | Status |
|---|---|
| Two roles, `employees.role` = `employee` (default) or `admin`, checked by `ck_employees_role_valid` | [code] [disposable PG] |
| Every `/api/v1/admin` route requires `CurrentAdmin`: 401 signed out, 403 employee; nothing changes and nothing is audited on a refusal | [disposable PG] (all 10 routes, both cases) |
| A test fails if any admin route lacks the dependency, or if the OpenAPI admin routes differ from the routes tested for 401/403 | [disposable PG] |
| Role read from the database on every request (fresh session, `populate_existing`): a revoked role gets 403 at the next request of the same session; a deactivated admin is signed out | [code] [disposable PG] |
| No public bootstrap: no route, registration field, default account, password or setting grants admin; registration creates `employee`; `role`/`is_admin` in registration bodies → 422; no request schema has such a field | [code] [disposable PG] |
| All bookings of all employees, filtered (dates, room, employee, status, text with literal `%`/`_`), paged; descriptions never listed | [disposable PG] |
| Cancel on behalf: reason 3–300 characters required; row-locked against the booker's own cancellation (race test); 409 cancelled or ended, 404 unknown; booker sees "Cancelled by the office" and the reason | [disposable PG] [local] |
| Rooms: create, edit (name unique ignoring case, capacity 1–500 and not removable, description, amenities), deactivate and reactivate; existing bookings kept; HQ room cannot be deactivated; no booking lands after a deactivation (race test) | [disposable PG] [local] |
| Utilisation per room over office hours and working days, confirmed bookings clipped to open time, ≤ 92 days | [disposable PG] |
| Booking policies shown read-only (still environment variables) | [disposable PG] |
| Audit trail: one row per change, in the same transaction (a forced audit failure rolls the change back); no-op edits write nothing | [disposable PG] |
| Audit append-only for the application: trigger refuses UPDATE and DELETE | [disposable PG]. TRUNCATE or dropping the trigger by the table's owner is **not** prevented (needs separate database roles) |
| `bookings.cancelled_by`/`cancel_reason` both NULL, or both set on a cancelled booking (`ck_bookings_admin_cancellation_valid`) | [disposable PG] |
| Provisioning, local: `scripts/admin_role.py` (dry run by default, loopback only, never 5432, exactly one account by exact email, locked row, role + audit in one transaction, 0012 required, concurrent grants make one change) | [disposable PG] |
| Provisioning, Neon: owner-run SQL in DEPLOYMENT.md, section 12 | [disposable PG] only (section 6); **never run on Neon** |
| Admin screens: tab only for admins (app bar and phone bottom bar); `/admin` shows employees a notice and sends no admin request; bookings, rooms, utilisation, audit; loading, error with Try again, empty states; confirmations; toasts; responsive lists and a scrollable table | [local] (Vitest, fake API) |
| Sign-out forgets every cached admin and employee query | [local] |
| Private bookings, room-level opening hours, editing policies in the app, admin email notifications | [not implemented] (out of scope) |

### Google Calendar: F2 (events deleted by hand)

[code] [mocked] [disposable PG]: once a minute per instance, up to 5 upcoming,
confirmed, synced events not checked within `GOOGLE_CALENDAR_CHECK_MINUTES` (default
60; 0 = off), oldest first, claimed under a lease with `FOR UPDATE SKIP LOCKED`
(concurrent rounds check each event once). Results:

* present → nothing; deleted (status `cancelled`, or 404/410 on a readable calendar) →
  pending again → the normal create: with `GOOGLE_CALENDAR_RESTORE_DELETED=true`
  restored by `PUT` with `status: confirmed` under the **same** event id; with the
  default `false`, failed for good (booker and health see it). A purged id is created
  again under the same id. An id holding another booking's event → failed, never
  overwritten.
* A cancellation or manual retry during a check wins (revision and state compared
  under the lease); a stale check result after a lease takeover is discarded.
* Event ids are deterministic (`mrb` + booking id), so a check can never create a
  duplicate. Quota: at most about 10 reads a minute per instance (≈ 14,400 a day).
* Limits: an event that still exists but was edited by hand is reported present and
  not corrected; past events are not checked. **Restoration has no real external
  verification** (whether Google accepts the `PUT` on a cancelled event); it stays off.

### Google Calendar: F3 (after an uncertain create)

[code] [mocked] [disposable PG]: a create sent without an answer (`SentButUnanswered`),
or an attempt whose lease was taken over, opens a window
(`calendar_sync.verify_absent_until`, 0011, `GOOGLE_CALENDAR_VERIFY_MINUTES`, default
15). If the booking is then cancelled, the deletion is checked again about 2 minutes
later and at the window's end, deleting an event Google committed late. A retried
create uses the same id, so it never duplicates. Stale workers cannot record over a
newer revision; failed checks back off and stop after 8 (logged), after which a late
event could remain. **A mitigation heuristic, not a guarantee**: Google documents no
maximum delay.

## 2. Backend tests

Run in cycle 7B from the current tree, ten foreground groups of four files, one at a
time, each after a memory, process and database preflight. **[disposable PG] [mocked]**

| Result | Count |
|---|---|
| Passed | **1530** (1526 in the ten groups + 4 in the new `test_admin_provisioning_sql.py`) |
| Failed | **0** |
| Skipped | **1** (`test_deployment.py:244`: Windows does not allow creating symbolic links here) |
| Not run | **0** (41 test files) |

The four failures of the interrupted cycle 7 run (old tests expecting the pre-0012
`/me` and booking fields, and a `SELECT *` across the downgrade) were fixed and pass
individually and in the full run. After the groups ran, migration files were renamed
(section 5) and 0012's docstring corrected; all four migration test files were rerun
afterwards (91 passed) and the 0012 tests again after the docstring change (7 passed).
Ruff lint and format: clean. Explicit coverage: F2 `test_calendar_sync_presence.py`
(29), F3 `test_calendar_sync_verify.py` (15), admin API (58), role tool (15), migrations
(`test_admin_migration.py` 7 and three older files), registration and its journey.

## 3. Frontend tests

`npx vitest run --maxWorkers=1 --no-file-parallelism`, foreground: **354 passed, 0
failed, 17 files** [local]. The first run found 5 failures, all in the new
`admin.test.tsx`: four test mistakes (querying the nav before the app loaded, text
queries matching hidden button labels) and one product inconsistency (a straight
apostrophe in the cancel dialog's title, now `’` as elsewhere). After the full run one
test line was changed for TypeScript (`Array.prototype.at`); that file was rerun: 17
passed. Covered: role visibility and direct `/admin` access, every admin screen,
cancellation with a required reason, room create/edit/deactivate, utilisation, audit,
"Cancelled by the office", sign-out cache clearing, and all existing employee,
authentication, registration and session tests.

## 4. TypeScript, ESLint, build

| Check | Result |
|---|---|
| `tsc -b --noEmit` | passes [local] |
| `eslint .` | passes [local] |
| `npm run build` (`tsc -b && vite build`) | passes; JS 424 kB (132 kB gzip) [local] |
| Prettier | not used by this repository (no configuration; committed files do not follow its defaults) |

## 5. Migrations

**Final head: `0012`.** Chain 0001 … 0008 → 0009 `calendar_sync` → 0010 room names →
0011 `verify_absent_until` (F3) → 0012 role, administrator cancellation, `admin_audit`.

* 0009 and 0010 are byte-identical to their cycle 5 baseline (SHA-256 prefixes
  `6199ed0443016336`, `80ba20b3d6fd6fe4`). [code]
* **Dates corrected:** 0011 and 0012 were dated 2026-12-10 and 2026-12-11 (in the
  future, by mistake). Renamed to `20261209_1100_0011_calendar_sync_verify_window.py`
  and `20261209_1200_0012_office_admin_role_and_audit.py`, Create Date 11:00 and 12:00.
  Revision ids and `down_revision` unchanged; `alembic heads` = `0012 (head)`. [code]
* **Defect fixed in 0012's downgrade:** two constraints were dropped by names the
  naming convention prefixed again; now `op.f()`. Found by the migration tests.
* **0012 docstring corrected:** validation runs in the same transaction, so bookings
  are locked for the migration's duration; append-only does not stop the table owner.

| Path | Result |
|---|---|
| Empty → 0012, and 0012 → empty → 0012 | passes; HQ room `Classroom` [disposable PG] |
| 0008 → 0012 with 2 rooms, 3 bookings | every pre-existing booking column identical; rooms, employees identical; all roles `employee`; `calendar_sync`, `admin_audit` empty [disposable PG] |
| 0010 → 0012, same data | same [disposable PG] |
| 0012 → 0011 with an admin, an admin cancellation or an audit row | refuses, names the counts, changes nothing [disposable PG] |
| 0012 → 0011 → 0012 without such data | clean; bookings identical [disposable PG] |
| 0011 → 0010 with an open window / without | refuses / round-trips [disposable PG] |
| `alembic check` at 0012, after all changes | "No new upgrade operations detected" [disposable PG] |
| Any of this on PostgreSQL 18.7 (Neon) | **not done**: rehearse on a Neon branch |

## 6. Administrator provisioning SQL

`backend/tests/test_admin_provisioning_sql.py` reads the SQL blocks from
DEPLOYMENT.md, section 12, and runs them **verbatim** on the disposable test database
(the documented placeholder email is the test account's). [disposable PG] Results:

1. Revision 0012 and the database marker were confirmed before the run.
2. A fictitious employee (and a bystander) were created.
3. The read query returned exactly that one active employee.
4. The grant statement inserted 1 audit row and made exactly that account `admin`
   (the bystander stayed `employee`); the audit row has actor NULL, `role.grant`,
   the reason and `{"role": {"from": "employee", "to": "admin"}, "by": "Neon SQL editor"}`.
5. The same signed-in session then got 200 on an admin endpoint; the bystander 403.
6. Repeating the grant changed nothing ("INSERT 0 0").
7. The revoke statement inserted 1 row (`role.revoke`), the account is `employee`
   again, its session gets 403, and the grant row remains.
8. The grant changes nothing for a deactivated account or an unknown email.
9. The test database was left clean (fixture cleanup): 0 employees, 0 audit rows.

The SQL was **never** run against Neon.

## 7. F2 and F3 limitations

* Restoring deleted events (F2) is unverified against Google and off by default
  (`GOOGLE_CALENDAR_RESTORE_DELETED=false`).
* F2 does not detect events edited by hand, nor check past events.
* F3 narrows, but cannot close, the window in which a late Google event outlives a
  cancellation; checks stop after 8 failures.
* All Google behaviour here is [mocked]; nothing is [external].

## 8. Remaining external verification

| Item | Needed |
|---|---|
| 0005 → 0012 on PostgreSQL 18.7 | Neon rehearsal branch (DEPLOYMENT.md, section 5) |
| Docker image and Render start-up with this code | first deploy |
| Brevo delivery, link rewriting | DEPLOYMENT.md, section 7, before registration is enabled |
| Client IP header behind Render | DEPLOYMENT.md, section 3 |
| Google Calendar: create, cancel, retry, F2 restore on/off, F3 | throwaway calendar first |
| Admin screens in a real browser on phone and desktop | pilot smoke test |

## 9. Deployment readiness

**A release candidate for the owner's review, not ready to deploy.** Locally, the code,
tests, type check, lint and build all pass, and the migration chain is verified on
PostgreSQL 16. Deployment remains blocked on: the owner's review and commit, the Neon
18.7 rehearsal and migration to 0012 (**before** deploying: this code fails on older
schemas), the first deploy of this code, Brevo verification (registration stays off
until then), and creating the first administrator.

Security review [code] [disposable PG]: no public bootstrap; no role assignment through
registration or ordinary endpoints; role read from the database on every admin call;
audit append-only for the application and transactional with every change; an
employee can still cancel only their own bookings; admin cancellation requires a
reason; deactivating a room keeps its bookings; sign-out clears all cached data;
registration still requires email verification. **No issue requiring a security fix
before commit was found.** Noted, not blocking: the app's database role owns
`admin_audit` and could TRUNCATE it (README, "Database roles and privileges").

## 10. Remaining actions for the owner

1. Review the diff in full, especially: migrations 0011 and 0012 (new filenames);
   `app/admin.py`, `app/api/admin.py`, `app/auth/dependencies.py`;
   `scripts/admin_role.py`; the F2 parts of `app/google_calendar.py` and
   `app/calendar_sync.py`; `frontend/src/pages/AdminPage.tsx`; DEPLOYMENT.md
   sections 5 and 12.
2. Stage and commit as the project owner (no co-authors), push, open the PR, when you decide.
3. Neon: read the state (handoff, section 4); create `backup-before-0012` and
   `rehearsal-0012`; migrate and check the rehearsal; then `main`, with Render idle.
4. Render: deploy this commit by hand right after the migration; leave
   `GOOGLE_CALENDAR_RESTORE_DELETED` unset.
5. First administrator: the person signs in once; run the section 12 read and grant
   SQL in the Neon SQL editor; they sign in and open Admin.
6. Brevo (section 7), then decide `REGISTRATION_ENABLED`.
7. Optional: Google Calendar on a throwaway calendar, including F2 with restore off and
   on, before the real calendar.
