# Atrium final Git review (cycle 8B)

> **Historical record.** Kept as written on 2026-12-09. The current state, decisions and
> release history are in `docs/ATRIUM_MASTER_ROADMAP.md` and `DEPLOYMENT.md`. The Git
> commands in section 6 are the record of what was proposed for that release; they are not
> instructions to run now. Test counts below are those of that day: for example,
> `backend/tests/test_admin_provisioning_sql.py` is given as 4 tests and now holds 6, all
> of which CI requires (`.github/workflows/ci.yml`). Where the text cites a `README.md`
> section (such as "Late events"), that section has been in `docs/REFERENCE.md` under the
> same heading since 2026-12-14.
> Personal names, the production address and local profile paths were replaced with
> neutral wording on 2026-12-23; nothing else in the body was changed.

Prepared 2026-12-09 for the owner's review. **Nothing was staged, committed, pushed,
merged, deployed or migrated** while preparing it. No Neon, Render, Brevo or Google
service and no real `.env` was accessed. No application code, migration, model or test
was changed in this cycle; this file is the only addition.

Evidence labels as in `docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`: **[code]** read in
code, **[local]** tested on the laptop, **[disposable PG]** tested on the disposable
PostgreSQL 16.16 (port 5434), **[mocked]** Google replaced by fakes, **[external]**
verified against the real service (nothing yet).

## 1. Change inventory (read from Git, 2026-12-09)

| Item | Value |
|---|---|
| Branch | `feat/g15-calendar-sync` |
| HEAD | `d30a775b3a608d7bb6df1699eeb5898e9e90a467` |
| Target | `deploy/render-neon-brevo` at `2e2b867836b7fe61c1bdf73291fcf4e889a1ccb8` |
| Ahead / behind target | **4 / 0** (`2d2bc33`, `96fb2d1`, `b28c2ac`, `d30a775`); merge base = target HEAD, so the merge is a fast-forward |
| Staged | **0** |
| Uncommitted entries | **81** = 47 modified tracked + 34 untracked (80 before this file, plus this file) |
| Tracked diff | 47 files, **+2167 / −473** (`git diff --stat HEAD`) |
| Remote | `origin` = `github.com/notreallyflash/meeting-room-booking`; the branch is not pushed |
| Line endings | `core.autocrlf=true`, no `.gitattributes`: the index stores LF. The stat above is what will be committed; a much larger stat after staging would mean line-ending churn: stop. |

`git add -A --dry-run` lists exactly the intended paths (only `backend/`, `frontend/`,
`docs/`, `README.md`, `DEPLOYMENT.md`, `render.yaml`). Ignored and therefore never
staged: `.env` (root `.gitignore:3`, which also covers `backend/.env`), `frontend/dist/`,
`frontend/node_modules/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`. No scratchpad
file is inside the repository. A credential-pattern scan of every changed and untracked
file found only placeholders (`USER:PASSWORD` in DEPLOYMENT.md) and invented test
markers (`{SECRET}`, `pw-marker-91c`) used to prove scripts never print URLs.

### Modified tracked files (47)

Root (3): `DEPLOYMENT.md` (+280), `README.md` (+215), `render.yaml` (14).

Backend app and scripts (12): `app/api/auth.py` (5), `app/api/bookings.py` (118),
`app/api/health.py` (19), `app/auth/dependencies.py` (18), `app/bookings/service.py` (25),
`app/config.py` (16), `app/google_calendar.py` (360), `app/main.py` (34),
`app/models.py` (161), `app/rooms.py` (27), `scripts/google_connect.py` (2),
`scripts/seed_demo_rooms.py` (22); backend tests (11): `tests/conftest.py`,
`test_auth.py`, `test_bookings_api.py`, `test_calendar_sync_api.py`, `test_config.py`,
`test_google_calendar.py`, `test_google_connect.py`, `test_health.py`,
`test_registration.py`, `test_room_migrations.py`, `test_seed_demo_rooms.py`.

Frontend (21): `App.tsx`, `api/bookings.ts`, `api/client.ts`, `api/types.ts`,
`components/AppShell.tsx`, `components/bookings/BookingDetailsDialog.tsx`,
`components/bookings/NewBookingDialog.tsx`, `lib/calendar.test.ts`, `lib/rooms.test.ts`,
`lib/rooms.ts`, `pages/MyBookingsPage.tsx`, `pages/SchedulePage.tsx`, and tests
`booking`, `deployment`, `fakeApi.ts`, `myBookings`, `registration`, `rooms`,
`schedule`, `scheduleRegressions`, `scheduleViews` (all under `frontend/src/`).

### Untracked files (34, line counts)

| Area | Files |
|---|---|
| Migrations | `20261208_2100_0009_create_calendar_sync.py` (109), `20261209_1000_0010_rename_rooms.py` (153), `20261209_1100_0011_calendar_sync_verify_window.py` (71), `20261209_1200_0012_office_admin_role_and_audit.py` (170) |
| App | `app/admin.py` (341), `app/api/admin.py` (445), `app/calendar_sync.py` (830) |
| Scripts | `scripts/admin_role.py` (206), `scripts/calendar_sync_retry.py` (334), `scripts/calendar_sync_status.py` (158) |
| Backend tests | `sync_worker_process.py`, `test_admin_api.py`, `test_admin_migration.py`, `test_admin_provisioning_sql.py`, `test_admin_role.py`, `test_calendar_sync_migration.py`, `test_calendar_sync_monitoring.py`, `test_calendar_sync_presence.py`, `test_calendar_sync_retry.py`, `test_calendar_sync_state.py`, `test_calendar_sync_status.py`, `test_calendar_sync_verify.py`, `test_registration_journey.py`, `test_room_rename_migration.py` (14) |
| Frontend | `api/admin.ts` (113), `components/AdminOnly.tsx` (23), `lib/calendarSync.ts` (41), `pages/AdminPage.tsx` (733), `test/admin.test.tsx`, `test/calendarSync.test.tsx` |
| Docs | `docs/RELEASE_HANDOFF_CYCLE5.md`, `docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md`, `docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`, `docs/FINAL_GIT_REVIEW_CYCLE8B.md` |

Every backend path above is under `backend/`, every frontend path under `frontend/src/`.

## 2. High-risk changes

| # | Change | What and why | Tests | Limitations | Reason not to commit? |
|---|---|---|---|---|---|
| 1 | **0009** `calendar_sync` | New table: one row per booking (desired present/absent, state, lease, revision, attempts, last error), partial due index. Makes Google sync durable instead of fire-and-forget. Downgrade refuses while work is pending or failed. Hash `6199ed0443016336`, unchanged since the cycle 5 review. | `test_calendar_sync_migration.py`, state and worker tests [disposable PG] | Downgrade takes no lock (cycle 6 concern); no backfill for older bookings | No |
| 2 | **0010** room names | Renames rooms by fixed id (HQ → `Classroom`; seeded Boardroom/Collaboration Room → Meeting Room/Workspace), checksums rooms and bookings, aborts on anything else. Hash `80ba20b3d6fd6fe4`, unchanged. | `test_room_rename_migration.py` [disposable PG] | A comment mentions a "pre-deploy step" that does not exist (cycle 6) | No |
| 3 | **0011** verify window | One nullable column `calendar_sync.verify_absent_until`, due index widened via a temporary name. Needed by F3. Downgrade refuses while a window is open. | 3 tests in `test_calendar_sync_migration.py` [disposable PG] | none beyond F3's | No |
| 4 | **0012** admin | `employees.role` (default `employee`, checked), `bookings.cancelled_by`/`cancel_reason` (both or neither, only on cancelled), append-only `admin_audit` with trigger. Downgrade refuses with any admin, admin cancellation or audit row. Downgrade constraint names fixed (`op.f`) in cycle 7; docstring corrected in 7B. | `test_admin_migration.py` (7), `alembic check` clean [disposable PG] | Same-transaction validation locks `bookings` for the migration; the table owner can still TRUNCATE the audit table | No |
| 5 | `app/calendar_sync.py` (new, 830) | Durable queue: `mark_present`/`mark_absent` in the booking's own transaction; leases with `FOR UPDATE SKIP LOCKED`; revision-checked recording; backoff, 8 attempts; worker started in `main.py` only when sync is on; health word; F2 presence rounds (≤ 5/min); F3 windows. | `test_calendar_sync_state/api/monitoring/retry/status/presence/verify.py`, `sync_worker_process.py` (multi-process) [disposable PG] [mocked] | Keeps Neon awake while Render is awake and sync is on | No |
| 6 | `app/google_calendar.py` (+360) | Deterministic event ids (`mrb` + booking id); `SentButUnanswered` for unknown outcomes; `check_event` (present/deleted/foreign); `_restore` via `PUT status=confirmed` only when `GOOGLE_CALENDAR_RESTORE_DELETED=true`. | `test_google_calendar.py`, `test_calendar_sync_presence.py` [mocked] | **Restore never run against Google**; off by default | No |
| 7 | `app/admin.py` (new, 341) | Admin logic: audit row in the same transaction as each change; room create/update/(de)activate with `FOR UPDATE`; cancel on behalf locks the booking row; utilisation over office hours (≤ 92 days). | `test_admin_api.py` incl. rollback-on-audit-failure and two race tests [disposable PG] | Utilisation applies current office hours to the past | No |
| 8 | `app/api/admin.py` (new, 445) | 10 routes under `/api/v1/admin`, all `CurrentAdmin`; error mapping 404/409/422; booker sees reason via `OwnBookingOut.cancelled_by_office`/`cancel_reason`. | route-enumeration and OpenAPI-coverage tests, 401/403 for every route [disposable PG] | Admins see names, emails, titles (no private bookings exist) | No |
| 9 | `app/auth/dependencies.py` (+18) | `get_current_admin`: 403 unless the row just read for the session has `role = admin`. | revocation-at-next-request, deactivated admin → 401 [disposable PG] | — | No |
| 10 | `scripts/admin_role.py` (new) | Owner tool: grant/revoke by exact email, dry run by default, loopback only, never 5432, role + audit in one transaction. | `test_admin_role.py` (15) [disposable PG] | Local only; Neon uses the section 12 SQL (tested verbatim by `test_admin_provisioning_sql.py`, 4) | No |
| 11 | Registration and auth | `registration.py` itself is **unchanged**. `/me` (`api/auth.py`) adds `role`. Tests added: completed registration is `employee`; `role`/`is_admin` in either registration body → 422; no request schema has a role field. | `test_registration.py`, `test_auth.py`, `test_admin_api.py` [disposable PG] | — | No |
| 12 | Frontend Admin and navigation | `AdminPage.tsx` (bookings, rooms, utilisation, audit), `AdminOnly.tsx` guard (notice for employees, no admin request), Admin tab only when `role === 'admin'`, "Cancelled by the office" for bookers; admin queries cleared on sign-out. | `admin.test.tsx` (17) and the full suite [local] | Display only; the server is the authority | No |
| 13 | `render.yaml` | `ROOM_NAME` `HQ Meeting Room` → **`Classroom`** (matches 0010); the three `GOOGLE_*` keys declared with `sync: false` (empty = sync off). `REGISTRATION_ENABLED: "false"` and `autoDeployTrigger: "off"` unchanged. | `test_deployment.py` [local] | Applying this Blueprint before migrating makes `ROOM_NAME` disagree with the stored name: migrate first | No |
| 14 | `DEPLOYMENT.md` (+280) | §5 rewritten for 0012 with one per-state table and stop conditions; migrate-before-deploy; §11 F2/F3 behaviour; §12 administrators with owner-run SQL (tested verbatim); new optional settings. | provisioning SQL test [disposable PG]; consistency reviewed in cycle 8A | Steps for Neon 18.7, Render, Brevo, Google remain unverified | No |

## 3. Release integrity

| Check | Result |
|---|---|
| Migration chain ends at 0012; `alembic heads` = `0012 (head)` | yes [code] |
| 0009 / 0010 hashes `6199ed0443016336` / `80ba20b3d6fd6fe4` | match [code] |
| Local seed script pinned to 0008 (`seed_demo_rooms.py:83`, port 5433 `booking`) | yes [code] |
| Registration never creates an admin | yes [code] [disposable PG] |
| Every admin route requires server-side authorisation | yes [disposable PG] |
| Admin mutations audited in the same transaction | yes [disposable PG] |
| F2 restoration off by default (`google_calendar_restore_deleted: bool = False`) | yes [code] |
| F3 documented as a heuristic (README "Late events", DEPLOYMENT §11, cycle 7 report) | yes |
| `ROOM_NAME=Classroom` in `render.yaml` and DEPLOYMENT §2 | yes |
| `REGISTRATION_ENABLED` `false` until Brevo is tested | yes (`render.yaml`, DEPLOYMENT §7) |
| Render requires migration before deployment (no pre-deploy step; DEPLOYMENT §5) | documented |

## 4. Test evidence (cycle 7B, unchanged since: no code changed in 8A or 8B)

| Check | Result |
|---|---|
| Backend | **1530 passed, 1 skipped, 0 failed, 0 not run** (41 files, ten foreground groups) [disposable PG] [mocked] |
| Frontend (Vitest, one worker) | **354 passed** [local] |
| TypeScript, ESLint, production build | pass [local] |
| `alembic check` at 0012 | no drift [disposable PG] |
| Migrations empty/0008/0010 → 0012, guarded downgrades | pass [disposable PG] |
| Anything on PostgreSQL 18.7, Render, Brevo or real Google | **not done** |

## 5. Commit grouping

**Recommendation: one cohesive release commit.**

* For: it is the only state that was tested as a whole (1530 + 354 tests, build,
  migration chain). The features share files: `app/models.py`, `app/google_calendar.py`,
  `app/api/bookings.py`, `tests/conftest.py`, `frontend/src/test/fakeApi.ts`,
  `api/types.ts`, README and DEPLOYMENT each mix sync, rooms and admin changes. Splitting
  them needs hunk-level staging (`git add -p`) and produces intermediate commits that
  were never run; a wrong split could leave a commit whose code needs a migration it
  does not contain.
* Against: a large commit is harder to review and to bisect. Mitigated by the review
  tables above and the per-cycle documents.
* Alternative, if you want smaller pieces without untested states: two commits,
  (1) all code, migrations, tests and `render.yaml`; (2) documentation only
  (`README.md`, `DEPLOYMENT.md`, `docs/*`). Commit 1 is exactly the tested code; commit 2
  changes no behaviour.

## 6. Commands for the owner (PowerShell; not run)

Run from `<path-to>\atrium-g15`, only after your review. Each check says what to
expect; stop if it differs.

```powershell
cd <path-to>\atrium-g15
git status --short --branch            # expect: ## feat/g15-calendar-sync, 47 " M", 34 "??", nothing staged
git diff --cached --name-only          # expect: empty

# 1. Tracked changes: exactly the 47 modified files (git add -u never adds untracked or ignored files).
git diff --name-only | Measure-Object | Select-Object -ExpandProperty Count   # expect: 47
git add -u

# 2. Untracked files, named one by one (.env and other ignored files cannot match these paths).
git add -- `
  backend/alembic/versions/20261208_2100_0009_create_calendar_sync.py `
  backend/alembic/versions/20261209_1000_0010_rename_rooms.py `
  backend/alembic/versions/20261209_1100_0011_calendar_sync_verify_window.py `
  backend/alembic/versions/20261209_1200_0012_office_admin_role_and_audit.py `
  backend/app/admin.py backend/app/api/admin.py backend/app/calendar_sync.py `
  backend/scripts/admin_role.py backend/scripts/calendar_sync_retry.py backend/scripts/calendar_sync_status.py `
  backend/tests/sync_worker_process.py backend/tests/test_admin_api.py backend/tests/test_admin_migration.py `
  backend/tests/test_admin_provisioning_sql.py backend/tests/test_admin_role.py `
  backend/tests/test_calendar_sync_migration.py backend/tests/test_calendar_sync_monitoring.py `
  backend/tests/test_calendar_sync_presence.py backend/tests/test_calendar_sync_retry.py `
  backend/tests/test_calendar_sync_state.py backend/tests/test_calendar_sync_status.py `
  backend/tests/test_calendar_sync_verify.py backend/tests/test_registration_journey.py `
  backend/tests/test_room_rename_migration.py `
  frontend/src/api/admin.ts frontend/src/components/AdminOnly.tsx frontend/src/lib/calendarSync.ts `
  frontend/src/pages/AdminPage.tsx frontend/src/test/admin.test.tsx frontend/src/test/calendarSync.test.tsx `
  docs/RELEASE_HANDOFF_CYCLE5.md docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md `
  docs/FULL_PRODUCT_COMPLETION_CYCLE7.md docs/FINAL_GIT_REVIEW_CYCLE8B.md

# 3. Verify before committing.
git status --short                                   # expect: 81 staged entries (47 M, 34 A), no "??" left
git diff --cached --name-only | Select-String -Pattern '(^|/)\.env' # expect: no output
git diff --cached --stat | Select-Object -Last 1      # expect: 81 files changed; tracked part as +2167 / -473
git diff --cached --check                            # expect: no output

# 4. Commit as yourself, no co-authors.
git -c user.name="<owner name>" commit -m "feat: Office Administrator, durable Google Calendar sync and corporate room names (migrations 0009-0012)" -m "Adds calendar_sync (0009) with a lease-based background worker, the corporate room names (0010), the F3 verification window (0011) and the Office Administrator role with an append-only audit trail (0012). Admin API and screens, owner-only provisioning (scripts/admin_role.py; DEPLOYMENT.md section 12). F2 restoration of events deleted by hand is off by default. Neon must be migrated to 0012 before this is deployed."
git log -1 --format="%an <%ae>%n%s"                   # check the author; no Co-Authored-By trailer
```

For the two-commit alternative, at step 1–2 stage everything except `README.md`,
`DEPLOYMENT.md` and `docs/`, commit, then stage those and commit again.

Later, each only with your separate approval: `git push -u origin feat/g15-calendar-sync`,
then a pull request into `deploy/render-neon-brevo` (fast-forward possible: 0 behind).

## 7. Remaining deployment blockers

1. Your review of the diff and the commit (above).
2. Neon: read the state; branches `backup-before-0012` and `rehearsal-0012`; migrate and
   check the rehearsal on PostgreSQL 18.7 (never done yet); then `main`, Render idle.
3. Render: deploy this commit by hand immediately after the migration (this code fails
   on schemas older than 0012; `ROOM_NAME=Classroom` needs 0010).
4. Brevo delivery and link checks (DEPLOYMENT §7); registration stays off until then.
5. First administrator via the §12 SQL on Neon.
6. Optional: Google Calendar on a throwaway calendar first; F2 restoration stays off.

**Stopping here for the owner's review and explicit Git approval.**
