# Meeting Room Operations Platform V2: specification (DRAFT)

> **Historical document.** This is the V2 design draft of 2026-12-04 to 2026-12-06, kept
> unchanged in Git for its rationale. It is not the approved specification: parts were
> built differently or not at all (for example the migration numbering and the Google
> Calendar design). What was built and decided is in `docs/ATRIUM_MASTER_ROADMAP.md`.
> The status line below describes the draft as it was then.

Status: **draft for review, Phase 1 (audit and preparation). Not approved. Not committed.**
Branch: `feat/v2-multi-room-calendar`, created from `2e2b867`.

This document keeps two things apart:

* **Part A, verified existing facts.** Each was checked in the repository, by running
  the test suites, or against a database. Each says how it was verified.
* **Part B, proposed V2 decisions.** Proposals for review. Part B is implemented only
  where marked: Slice 1A, Slice 1B and the read-only rooms list (B.8), on this branch
  only. None of them is on production, and Neon is still at revision 0004.

The production database facts in A.4 come from a read-only inspection of Neon. The one
production question still open, whether `CREATE EXTENSION` actually succeeds, is proven
on a disposable Neon branch, never on production (B.2).

---

## Part A: Verified existing facts

### A.1 Baseline (run on 2026-12-04, branch `feat/v2-multi-room-calendar` at `2e2b867`)

| Check | Command (from project configuration) | Result |
|---|---|---|
| Backend tests | `pytest` (`backend/pyproject.toml`, `testpaths = ["tests"]`) | 993 passed, 1 skipped, 0 failed, 0 collection errors |
| Skipped test | `tests/test_deployment.py:244` | Windows does not allow creating symbolic links here |
| Backend lint | `ruff check .` | All checks passed |
| Backend format | `ruff format --check .` | 62 files already formatted |
| Backend types | (none) | No type checker is configured or installed |
| Frontend tests | `vitest run` (`npm test`) | 174 passed, 9 files |
| Frontend lint | `eslint .` (`npm run lint`) | Clean |
| Frontend types | `tsc -b` (part of `npm run build`) | OK |
| Production build | `vite build` (part of `npm run build`) | OK: JS 366.65 kB (114.56 kB gzip), CSS 33.61 kB |

**Test database isolation (verified).**

* Database tests use only `TEST_DATABASE_URL`.
* `tests/db_safety.py` refuses any URL whose database name does not end in `_test`, or
  that may point at the same database as `DATABASE_URL`. It decides this from the URL
  text alone, before anything connects.
* The test database is on this machine only (loopback), in the local Docker
  PostgreSQL. Its host is not Neon.
* The fixtures run Alembic to head, then `TRUNCATE` the tables after each test. The
  project owner approved this for the disposable `*_test` database.

### A.2 Schema as defined by the repository (migrations 0001 to 0004)

Verified in `backend/app/models.py` and `backend/alembic/versions/`. The local `*_test`
database, migrated to `0004` on PostgreSQL 16.16, matches it exactly; this was checked
with the inspection script, read-only.

**`bookings`**

| Column | Type | Null | Default |
|---|---|---|---|
| id | uuid | NO | `gen_random_uuid()` |
| employee_id | uuid | NO | |
| title | text | NO | |
| description | text | YES | |
| start_at | timestamptz | NO | |
| end_at | timestamptz | NO | |
| status | text | NO | `'confirmed'` |
| created_at | timestamptz | NO | `now()` |
| updated_at | timestamptz | NO | `now()` |

Notes:

* The time columns are `start_at` and `end_at`, not `start_time` and `end_time`. Both are
  `timestamptz`, stored in UTC.
* There is **no `room_id` and no `rooms` table.**

Constraints and indexes:

* `pk_bookings`: primary key on `id`.
* `fk_bookings_employee_id_employees`: foreign key to `employees(id)`, `ON DELETE RESTRICT`.
* `ck_bookings_end_after_start`: `end_at > start_at`.
* `ck_bookings_status_valid`: `status IN ('confirmed', 'cancelled')`. These are the only
  two statuses. Cancelling sets the status; rows are never deleted.
* `ck_bookings_title_not_blank`: the trimmed title is 1 to 200 characters.
* **`ex_bookings_no_overlap`**: `EXCLUDE USING gist (tstzrange(start_at, end_at, '[)') WITH &&)
  WHERE (status = 'confirmed')`. This is the existing database-level double-booking guarantee
  for the single room. It needs no `btree_gist`, because it compares only a range.
* Index `ix_bookings_employee_id_start_at`, btree on `(employee_id, start_at)`.
* No triggers on `bookings`. No foreign keys point into `bookings`.

**Other tables:**

* `employees`: `id`, `full_name`, `email` (unique, `CHECK email = lower(email)`),
  `password_hash` (nullable), `is_active`, `created_at`, `updated_at`.
  * **There is no role or admin column.**
  * Trigger `trg_employees_revoke_sessions_on_activation_change`, from migration 0003,
    deletes an employee's sessions when `is_active` changes.
* `auth_sessions`: only the token's SHA-256 is stored.
* `login_throttles`: HMAC-SHA256 keys.
* `alembic_version`.

**Extensions:** only `plpgsql` is installed locally. `btree_gist` is available there
(1.2 to 1.7, `trusted = true`).

### A.3 Production connection security (verified)

* Production connections use `ssl=verify-full`, with the certifi CA bundle, as enforced by
  `backend/app/check_database_url.py` and `backend/scripts/migrate_neon.py`.
* The server version and schema facts are in A.4.

### A.4 Production database baseline: read-only inspection of Neon (verified)

**How it was obtained.**

* The project owner ran a **read-only** inspection script against production Neon:
  * the session defaulted to read-only, and `SET TRANSACTION READ ONLY` was the first
    statement;
  * `transaction_read_only = on` was checked before any query;
  * only `SELECT` and `SHOW` were run, then the transaction was rolled back.
* The output held only schema details, counts and yes/no answers. No credentials or
  connection details are recorded here.

| Fact | Production value |
|---|---|
| Server | PostgreSQL 18.7 (`3190d2f`) |
| Alembic revision | `0004` |
| `rooms` table | Does not exist |
| `bookings.room_id` | Does not exist |
| `bookings.attendee_count` | Does not exist |
| Overlap protection | Global GiST exclusion constraint `ex_bookings_no_overlap`, on `tstzrange(start_at, end_at, '[)')` for confirmed bookings (A.2) |
| Other `bookings` constraints | Valid status, non-blank title, end after start, foreign key to `employees` |
| Status values in use | `confirmed`, `cancelled` |
| Booking rows | 4 in total: 2 confirmed, 2 cancelled |
| Confirmed bookings | Both have already ended (none in the future) |
| Overlapping confirmed pairs | 0 |
| Rows with `end_at <= start_at` | 0 |
| Active employees | 6 |
| `btree_gist` | **Not installed**; trusted versions are available |
| Inspection role's privileges | `CREATE` on the database, `CREATE` on schema `public`, owns `bookings` |
| Triggers on `bookings` | None |
| Foreign keys referencing `bookings` | None |

**What this establishes for V2:**

* Production matches the repository's schema at revision `0004` (A.2).
* Every row satisfies the room-scoped constraint V2 will add: there are no overlaps and
  no invalid ranges.
* `btree_gist` must be installed by the V2 migrations.
* The privileges *permit* that for a trusted extension. Whether it actually succeeds is
  proven on a Neon branch first (B.2).
* **Not covered by the inspection:** the ownership of tables other than `bookings`
  (`employees`, `auth_sessions`, `login_throttles`, `alembic_version`). Any future
  migration that alters them must check this first (B.2).

### A.5 Current room representation (verified)

* **One room, set by configuration.** `ROOM_NAME` is a required setting
  (`backend/app/config.py:254`).
* It appears in `GET /api/v1/availability` as `room_name`, and in the API title
  (`backend/app/main.py:48`).
* The frontend displays it (for example `components/schedule/RoomHeader.tsx`,
  `lib/roomStatus.ts`).
* Nothing in the database identifies a room.

### A.6 Time handling (verified)

* `OFFICE_TIMEZONE` is validated with `zoneinfo.ZoneInfo` (`config.py:443`) and exposed as
  `settings.tz`.
* Day boundaries and the bookable window come from `app/bookings/schedule.py`
  (`day_bounds`, `operating_window`), computed in the office time zone.
* The API returns times converted to the office time zone, with their UTC offset.
* Booking rules (`app/bookings/rules.py`, settings):
  * `SLOT_MINUTES` boundaries;
  * `OFFICE_OPEN` and `OFFICE_CLOSE` (optional, both or neither);
  * `WORKING_DAYS`;
  * `MAX_BOOKING_MINUTES`;
  * `MAX_BOOKING_DURATION_HOURS` (default 8);
  * **bookings cannot start in the past.**

### A.7 API surface (verified)

All routes are under `/api/v1`.

| Area | Routes |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` |
| Availability | `GET /availability?date=` (one day: window, bookings, free and booked intervals) |
| Bookings | `POST /bookings`, `GET /bookings/mine`, `GET /bookings/{id}` (own only), `DELETE /bookings/{id}` (cancel own) |
| Registration | `GET /auth/registration`, `POST /auth/register`, `POST /auth/register/complete` (404 while disabled) |
| Health | `GET /health/live`, `GET /health` |

*(Updated on this branch only, not on production. Slice 1B: `POST /bookings` also
accepts an optional `room_id` and `attendee_count`, and every booking response includes
both. Slice 1 then added one route, the read-only `GET /rooms`. See B.8 for both.)*

**Privacy today:** every signed-in employee sees each booking's title and the booker's
full name. Email and description are visible only to the booker.

Other protections:

* `POST /bookings` refuses unknown fields, so a client cannot set `employee_id` or `status`.
* An Origin check, an HttpOnly session cookie, Argon2id, and login and registration rate
  limits (with `CLIENT_IP_HEADER=cf-connecting-ip` in production).

### A.8 Platform constraints (verified unless marked)

* **Render Free web services** (render.com/docs/free) do not support Shell, SSH or
  one-off jobs. A Free service spins down when idle, so in-process background work can
  be lost at spin-down.
* **Outbound traffic** that the service initiates counts towards outbound bandwidth, and
  unusually high outbound traffic can suspend Free web services. *(Stated by the
  project owner; not independently re-checked in this phase.)*
* **The frontend is served by the same FastAPI service** (`app/frontend.py`). A cold start
  therefore delays even the first HTML page.
* **Local Docker runs PostgreSQL 18 (`postgres:18-alpine`); Neon runs 18.7.** *(Updated in
  Slice 1A: local Docker ran 16 at the baseline, A.1 and A.2.)* The migration and backend
  tests ran on a throwaway PostgreSQL 18.7 container. The repository has no CI
  configuration yet.
* **Python dependencies:**
  * `httpx` is present.
  * **`cryptography` (for Fernet) is not** a declared dependency.
  * No Google client library is present.
* **Registration and Brevo email.** *(Reported by the project owner; not independently
  re-checked in this phase.)* An end-to-end production test succeeded:
  * a real registration email was delivered through Brevo;
  * its token was validated by production;
  * a password was created through the link;
  * the new account signed in.

  Registration was then disabled again (`REGISTRATION_ENABLED=false`), so the
  registration endpoints answer 404.

---

## Part B: Proposed V2 decisions (for review)

### B.1 Multi-room data model

**`rooms` table:**

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | `gen_random_uuid()` |
| name | text NOT NULL | 1 to 100 characters, stored trimmed (`CHECK (name = btrim(name))`); unique index on `lower(name)` |
| capacity | integer NULL | `CHECK ((capacity IS NOT NULL AND capacity BETWEEN 1 AND 500) OR (capacity IS NULL AND id = <HQ room id>))`: NULL ("unknown") is allowed only for the migration-seeded HQ room, until an admin sets it (B.10, #1). Every other room needs 1 to 500. |
| description | text NULL | at most 1000 characters |
| amenities | text[] NOT NULL DEFAULT '{}' | Codes from a **fixed whitelist**, enforced by array containment (below). GIN index for `@>` matching. |
| is_active | boolean NOT NULL DEFAULT true | Soft deactivation |
| created_at, updated_at | timestamptz | As in other tables |

**Amenities validation: a fixed whitelist enforced by array containment.**

The earlier draft proposed a `CHECK` that *every element* matches a pattern. In
PostgreSQL that needs `unnest()` in a subquery, and **CHECK constraints cannot contain
subqueries**. So that proposal is withdrawn. Two valid designs were compared:

| | A. Fixed whitelist on `text[]` (**chosen**) | B. Normalised tables |
|---|---|---|
| Schema | `CHECK (amenities <@ ARRAY['display','video_conferencing','whiteboard','speakerphone','wheelchair_access']::text[])` (the authoritative list, confirmed by the owner: B.10 #2) | `amenities(code PK, label, is_active)` plus `room_amenities(room_id, amenity_code)`, with foreign keys |
| Validity | Enforced by the database, with no subquery: `<@` is a plain operator on the column and a constant | Enforced by foreign keys |
| Finder query | `amenities @> :required`, GIN-indexed, one predicate | Grouping or relational division over the join table |
| Adding or removing an amenity | **Needs a migration** that replaces the CHECK | An admin data change; no migration |

**Why A:**

* The list is short and changes rarely.
* The finder query stays a single indexed predicate.
* It adds no tables or admin screens to the V2 core.
* B is the documented upgrade path if amenities ever need labels, icons, ordering or
  admin editing.

**Details of A:**

* **One source of truth in the app:** a constant (`AMENITY_CODES`). A test asserts that
  the migration's array literal equals it exactly, so the two can't drift apart.
* **No duplicates, stable order:** containment can't reject duplicates without a
  subquery, so the API normalises the list (removes duplicates and sorts) before
  writing. The database guarantees validity; the app guarantees tidiness.
* `CHECK (cardinality(amenities) <= 20)` bounds the array size without a subquery.

**Migration implications of A:**

* **Adding a code:** drop the old constraint, then `ADD CONSTRAINT … CHECK (…) NOT VALID`
  followed by `VALIDATE CONSTRAINT`. Widening can't invalidate any row, and the table is
  tiny.
* **Removing a code:** first a data migration removes it from every room
  (`array_remove`), then the constraint is narrowed. Otherwise validation fails.
* **Renaming a code:** add the new code, migrate the data, then remove the old one.

**Decided (B.10, #2):** exactly the five codes in the CHECK above, and no others.

**Initial room ("HQ Room") backfill:**

* The migration inserts one row with a **fixed, documented UUID**: `name`, `capacity`,
  `description = NULL`, `amenities = '{}'` and `is_active = true`. These are exactly the
  fields the 0006 downgrade guard compares (B.2, Rollback).
* "HQ Room" is a working title used throughout this spec.
* **Decided (B.10, #1):** the stored name is `HQ Meeting Room`, the production `ROOM_NAME`
  when 0006 was written (`render.yaml`; that the live Render value matches is to be
  confirmed before the production rollout). The capacity is **NULL ("unknown")**: V1
  never stored a seat count, and none is invented. Only this room may have a NULL
  capacity (the CHECK above); an admin sets the real one (Slice 2). Until then the V2
  booking modal and finder do not offer the room, and the V2 API refuses an
  `attendee_count` for it.
* Every existing booking (in production, 4 rows: 2 confirmed, 2 cancelled) is assigned
  to it, without changing any other column (B.2, 0007).
* The migration does not read `ROOM_NAME`, because migrations never read app settings.
  An admin can rename the room afterwards.
* `ROOM_NAME` becomes a deprecated fallback, used only for `/availability`'s
  `room_name` when no `room_id` is given (B.9, item 5; B.3). The setting is removed
  when `/availability` is retired (B.3).

**Booking relationship:**

* `bookings.room_id uuid NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT`.
* Index on `(room_id, start_at)`.
* Rooms are never hard-deleted once they have bookings.

**Attendee count: `bookings.attendee_count`.**

* **Column:** `attendee_count integer NULL`, with
  `CHECK (attendee_count IS NULL OR attendee_count BETWEEN 1 AND 500)`. The upper bound
  matches the room capacity bound.
* **History is never fabricated.** The four existing production bookings, and any
  created by V1 code, keep `attendee_count = NULL`, meaning "unknown".
  * The migration never backfills a guess: not 1, not the room's capacity.
  * The column therefore stays nullable permanently.
  * The API returns `null`, and the UI shows "not recorded".
* **New bookings:**
  * The V2 booking API requires `attendee_count`, an integer from 1 to 500. The V2
    booking modal always sends it.
  * While the room's capacity is unknown (NULL: only the HQ room, until an admin sets
    it), the V2 API refuses any `attendee_count` for it.
  * At write time, the server checks `attendee_count <= rooms.capacity` while holding
    the room row lock (`FOR SHARE`, the same lock that checks `is_active`). A capacity
    edit committed in parallel can't slip between the check and the insert.
  * The check is in the application, under that lock, because PostgreSQL CHECK
    constraints can't refer to another table. A trigger was considered, and rejected as
    hidden logic for no extra guarantee.
* **Changing a booking:**
  * **Moving a booking to another room, and editing `attendee_count`, are deferred**
    (B.7). V2 has no API for either: to change room or size, the booker cancels and
    books again. No V2 screen offers a move.
  * **Quick Extend** doesn't change room or attendees, so there's no capacity re-check.
    It still requires the room to be active, under the same `FOR SHARE` lock.
  * **Rules a future move must follow**, recorded so the deferral is not lost:
    * a dedicated endpoint, `PATCH /api/v1/bookings/{id}/room`, for the booker or an
      admin, only for a confirmed booking that has not started;
    * in one transaction: lock the booking `FOR UPDATE`, then **both** room rows,
      `FOR SHARE`, in ascending `id` order so that two opposite moves cannot deadlock;
    * check that the target room is active, and `attendee_count <= capacity` there.
      A historical booking with NULL must have the count stated by the user; the server
      never infers it;
    * update `room_id`; the room-scoped constraint decides conflicts (409);
    * increment `calendar_revision` and queue `(g, upsert)` in the same transaction.
      The event ID is unchanged: a move is an ordinary update, not a new lifecycle.
* **Changing a room:** an admin lowering a room's capacity takes `FOR UPDATE` on the
  room row. Existing bookings are never cancelled or edited.
  * **Decision still open (B.10, #3):** if future confirmed bookings in that room have a known
    `attendee_count` above the new capacity, should the change be refused (strict), or
    allowed with a warning listing those bookings and an "over capacity" flag in the
    inspector (lenient)? The recommendation is lenient, with a warning, because a
    capacity edit should not silently invalidate meetings people already planned.
* **V1 compatibility** during the expand phase (B.2): V1 code inserts without
  `attendee_count`, and the column's NULL allows that. Requiring it for new bookings is
  enforced by the V2 API, not by a NOT NULL constraint.
  * **Decision still open (B.10, #4):** the cut-over point after which the V1 booking path
    (no `room_id` and no `attendee_count`) is switched off.

**Roles: a prerequisite for admin features.**

* Add `employees.role text NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'admin'))`.
* Admins are granted only by a guarded owner-run script, like the existing Neon
  utilities. V2 has no self-service way to grant admin.
* Role checks read the current row on every request, as the session lookup already
  does, so a demotion takes effect immediately.

**Admin-only room management:**

* `POST /api/v1/admin/rooms`, `PATCH /api/v1/admin/rooms/{id}`.
* `POST /api/v1/admin/rooms/{id}/deactivate` and `/activate`.
* Every change writes an audit event (B.6).

**Soft deactivation rules:**

* Deactivation never cancels or moves existing bookings. Existing bookings stay visible
  and can still be cancelled by their bookers.
* The admin sees how many future confirmed bookings the room has before confirming.
* New bookings and extensions for an inactive room are refused.
* **No race with an in-flight booking:**
  * booking creation and extension lock the room row with `FOR SHARE`, then check
    `is_active`;
  * deactivation takes `FOR UPDATE`.
* Inactive rooms are hidden from the finder and from Book Now. Admins can still see them
  in the calendar with a marker.
* Capacity and amenity edits never change existing bookings.

**Room-aware overlap protection:**

```sql
EXCLUDE USING gist (room_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&)
  WHERE (status = 'confirmed')
```

This needs `btree_gist`, for `uuid` equality inside a GiST index. Application-level
checks such as `has_conflict` are kept for friendly messages only. The constraint
remains the guarantee.

**Open policy question (B.10, #5):** may one employee hold overlapping bookings in different rooms?
The proposal is to allow it, with a warning in the UI and no constraint.

### B.2 Migration sequence and rollback (expand, then contract)

The approach keeps each step small, and keeps V1 code working against the new schema,
so a code rollback never needs a schema rollback. Each step is reversible by a schema
downgrade only while no multi-room data exists ("Rollback" below).

**Starting point (production, A.4):**

* revision `0004`;
* four bookings, all of them with no overlaps and valid ranges;
* `btree_gist` not installed but trusted versions available;
* the migration role has `CREATE` on the database and on `public`, and owns `bookings`.

1. **0005: `btree_gist`, created only if absent, and remembered as ours.**
   * **Privileges:** the inspection shows the role has `CREATE` on the database, which is
     what a trusted extension needs.
   * **Proof before production:** the actual `CREATE EXTENSION` is first run on a
     **disposable Neon branch** made from production. The production run happens only
     after that succeeds.
   * **Upgrade:**
     * if `btree_gist` is already installed, do nothing;
     * otherwise `CREATE EXTENSION btree_gist`, then mark it with
       `COMMENT ON EXTENSION btree_gist IS 'mrb:created-by-0005'`.
   * **Downgrade never drops an extension that existed before the migration.** It runs
     `DROP EXTENSION btree_gist` (RESTRICT, never CASCADE) only when the comment is
     exactly that marker. Without the marker, it leaves the extension in place.
   * If anything still depends on the extension, RESTRICT makes the drop fail. Then the
     downgrade stops with a clear message, rather than removing dependent objects.
2. **0006: create `rooms` and insert the initial room** (the fixed UUID).
   * Includes the amenity whitelist CHECK and the GIN index.
   * Name `HQ Meeting Room`, capacity NULL ("unknown"), no description, no amenities,
     active (decided: B.1, B.10 #1).
   * **Downgrade** drops the table, only if the multi-room guard and the initial-room
     check pass ("Rollback" below).
3. **0007: add `bookings.room_id` and `bookings.attendee_count`. History is unchanged.**
   * **`room_id`:** `ADD COLUMN room_id uuid NOT NULL DEFAULT '<initial room uuid>'`.
     * On PostgreSQL 11 and later, a constant default is stored once in the catalog.
       Existing rows take that value **without being rewritten or updated**.
     * There is no `UPDATE`, so no row's `title`, times, `status`, `created_at` or
       `updated_at` changes. `updated_at` is maintained only by the ORM, and A.4
       confirms `bookings` has no triggers.
     * Every existing booking, confirmed and cancelled alike, is assigned to the
       initial room.
   * **Foreign key:** `ADD CONSTRAINT … FOREIGN KEY (room_id) REFERENCES rooms(id) ON
     DELETE RESTRICT NOT VALID`, then `VALIDATE CONSTRAINT`.
   * Index on `(room_id, start_at)`.
   * **`attendee_count`:** `ADD COLUMN attendee_count integer NULL` with its CHECK (B.1).
     There is no backfill: existing bookings stay NULL ("unknown").
   * **The `room_id` default stays during the transition,** so V1 code, which inserts
     without `room_id`, keeps working after the migration.
   * **Verification inside the migration:** the booking row count, and a checksum of
     **every original column**,
     `(id, employee_id, title, description, start_at, end_at, status, created_at,
     updated_at)`, are identical before and after. If not, the transaction aborts.
     * The checksum is taken over the rows in `id` order, using each row's text
       representation, so a NULL `description` is compared as NULL rather than skipped.
     * If a later migration adds a column to `bookings` before 0007 runs, it must be
       added to this list. The test in "Room concurrency tests" compares the list with
       the table's actual columns at revision 0006.
4. **0008: replace the global overlap constraint with a room-scoped one.**
   * **Pre-check:** the number of overlapping confirmed pairs *within the same room* must
     be 0, or the migration aborts with a clear message. Production today has 0 pairs
     globally (A.4), so it is 0 per room too.
   * **Add the new constraint first:**
     `ex_bookings_room_no_overlap EXCLUDE USING gist (room_id WITH =,
     tstzrange(start_at, end_at, '[)') WITH &&) WHERE (status = 'confirmed')`.
   * **Then** drop `ex_bookings_no_overlap`. Both are in force for a moment, so there is
     never a time without protection. With one room they are equivalent.
   * The V1 code that recognises the old constraint name must be updated in the same
     release (B.9, item 3).
5. **0009: `employees.role`** (default `'employee'`).
   * **Requires the migration role to own `employees`.** This was not covered by the
     inspection (A.4), so the upgrade script's preflight checks it (below).
**Dependencies between migrations** (a linear Alembic chain, 0004 → 0005 → … → 0009):

| Revision | Needs | Why |
|---|---|---|
| 0005 `btree_gist` | 0004 | None, beyond the chain |
| 0006 `rooms` | 0005 | Only the chain order. The `rooms` table itself needs no extension. |
| 0007 `room_id`, `attendee_count` | 0006 | The foreign key and default refer to the initial room's row |
| 0008 room-scoped constraint | 0005, 0007 | `btree_gist` for `uuid WITH =`; the `room_id` column |
| 0009 `employees.role` | 0008 (chain) | Independent of rooms. Can ship later with Slice 2, but stays after 0008 in the chain. |

**Later, a separate contract migration (not numbered yet):** drop the `room_id` default
once V2 is stable and V1 can no longer be redeployed.

**Rollback: two different things.**

* **Code-only rollback (the normal path).** Redeploy the previous application version
  and leave the schema where it is. Nothing in the database is touched or lost.
  * It works while the `room_id` default exists (B.2, contract step): V1 code inserts
    without `room_id`, and the booking lands in the initial room.
  * V1 code is room-unaware. With more than one room in use, it treats every room's
    bookings as one room: it is more restrictive (it may refuse a slot that is free in
    the initial room) and its availability shows other rooms' bookings, but it never
    double-books the initial room, and it loses no data.
  * This is the rollback to use once any multi-room data exists.
  * **Privacy limits the rollback target.** Once any booking has `is_private = true`,
    a code-only rollback must target an application version that **already enforces
    the privacy policy** (B.6) on every route it serves, `/availability` included.
    **Redeploying an unmodified pre-privacy build, such as V1 at `2e2b867` or any
    build from before the policy shipped, is prohibited** after private bookings
    exist: it would show their titles and bookers to every employee. The release
    notes for the privacy release record it as the earliest permitted rollback
    target. Privacy is not relaxed to make a rollback possible.
* **Full schema downgrade (exceptional).** Runs the Alembic downgrades and removes V2
  tables and columns. Each downgrade checks its preconditions **first, in the same
  transaction**, and **refuses** (raising, so nothing changes) when it would discard
  data:

  | Downgrade | Refuses if any of these is true |
  |---|---|
  | **0009 → 0008** (drop `employees.role`) | Any employee has `role = 'admin'`. The error says that admin role assignments would be lost; nothing is altered, and admins are never converted to employees. With no admins, it drops the column normally. |
  | **0008 → 0007** (back to the global constraint) | Any overlapping confirmed pair across all rooms (the global constraint could not be created); **or** the multi-room guard below fails |
  | **0007 → 0006** (drop `room_id`, `attendee_count`) | The multi-room guard fails; **or** any booking has a non-NULL `attendee_count` (recorded counts would be lost) |
  | **0006 → 0005** (drop `rooms`) | The multi-room guard fails; **or** **any** field 0006 inserted for the initial room differs from the inserted value: `name`, `capacity`, `description`, `amenities` or `is_active` (an admin's edits would be lost). The comparison is NULL-safe (`IS DISTINCT FROM`), so a description added to a NULL one is caught. The guard's field list must equal 0006's insert list; a test compares them. |
  | **0005 → 0004** | The marker rule (B.2, 0005): only drops `btree_gist` if 0005 created it, with RESTRICT |

  **The multi-room guard** refuses if any of these is true:
  * `rooms` holds any row other than the initial room, active or inactive;
  * any booking's `room_id` is not the initial room, cancelled bookings included.

  The overlap check alone is not enough. A second room with no overlapping bookings,
  or one holding only cancelled or past bookings, still carries configuration and
  history that a downgrade would destroy.
* **No silent override.** A refused downgrade can proceed only with a deliberate,
  owner-approved data-preservation strategy: for example a Neon branch taken
  immediately before, plus a verified export of `rooms`, every booking's `room_id` and
  `attendee_count`, and every employee's `role`. That strategy is **not defined in this
  spec** (B.10). Until one is approved, the downgrade code has no flag that skips these
  checks.
* **In practice:** once a second room exists, any attendee count is recorded, or any
  admin is assigned, a full schema downgrade is refused, and rollback is code-only.

**On Neon:**

* Before each production migration:
  * create a Neon branch as a backup;
  * run the read-only inspection;
  * update `backend/scripts/migrate_neon_expected.json`.
* **The existing `migrate_neon.py` cannot be used for V2.** Its preflight stops on any
  existing table, because it was built only to create the schema on an *empty*
  database. V2 needs a new guarded upgrade script built the same way:
  * hidden URL prompt;
  * isolation and verified TLS;
  * a read-only preflight that requires the exact current revision and the expected
    schema fingerprint;
  * a typed confirmation;
  * one transaction per revision;
  * read-only verification against the new expected fingerprint.

  Never apply migrations ad hoc.
* **Permission preflight**, part of the new upgrade script, read-only and before
  anything runs. It checks exactly what the *pending* revisions need:

  | Needed for | Check |
  |---|---|
  | 0005 | `CREATE` on the database (to install a trusted extension) |
  | 0006 | `CREATE` on schema `public` |
  | 0007, 0008 | The role owns `bookings` (`ALTER TABLE`). A.4 confirmed this; it is re-checked anyway. |
  | **0009** | **The role owns `employees`.** Not established by the A.4 inspection. **0009 does not start unless this passes.** |
  | Every revision | `SELECT` and `UPDATE` on `alembic_version`. Alembic updates its row; ownership is not needed. |
  | Any later revision | Ownership of every table it alters, declared in the revision and checked the same way |

  A missing privilege stops the script before any change.
  * `auth_sessions` and `login_throttles` are not altered by 0005 to 0009, so their
    ownership is not required now. It is still unverified, and must be checked before
    any future migration that alters them.
* `ALTER TABLE` and the exclusion constraint take short `ACCESS EXCLUSIVE` locks. The
  bookings table is tiny (4 rows), so the pause is negligible. Schedule it outside
  office hours anyway.

**Test parity (decided, B.10 #9):** local Docker moved to `postgres:18-alpine` in Slice 1A,
to match Neon; the migration tests ran on PostgreSQL 18.7. The repository has no CI
configuration yet; one added later must use PostgreSQL 18 too.

**Room concurrency tests**, all against the real PostgreSQL *(Slice 1B,
`backend/tests/test_room_bookings.py`: parallel requests for one room give exactly one
booking; parallel requests across three rooms give one booking per room; a held lock
for one room does not delay another room; a cancelled booking frees its slot in its
room. Still to come: the deactivation race, with Slice 2's deactivation, and the
extension race, with Quick Extend in Slice 4)*:

* N parallel requests for the same room and overlapping slot create exactly one booking;
  the rest get 409.
* Parallel requests for different rooms in the same slot all succeed.
* Deactivation racing a booking: either the booking commits before deactivation, or it
  is refused. Never a booking in an inactive room created after deactivation committed.
* An extension racing a new booking in the same room: exactly one wins.
* A cancelled booking frees its slot for the same room only.
* **Migration tests**, on a database seeded with V1 bookings (confirmed, cancelled, past
  and future):
  * upgrade and downgrade of 0005 to 0009 preserve every booking's original columns
    (checksum), assign them all to the initial room, and leave `attendee_count` NULL;
  * the 0005 downgrade keeps a pre-existing `btree_gist`;
  * the 0008 downgrade aborts when confirmed bookings in different rooms overlap;
  * the 0006, 0007 and 0008 downgrades each refuse when a second room exists (active,
    inactive, or with only cancelled bookings), when a booking references a non-initial
    room, when 0007 would drop a recorded `attendee_count`, and when 0006 would drop
    edits to any initial-room field (`name`, `capacity`, `description`, `amenities`,
    `is_active`), each tested separately; nothing changes when they refuse;
  * the 0009 downgrade, with at least one admin: refuses, with the error naming lost
    admin assignments, and the schema and every employee's data are unchanged; with no
    admins: succeeds and drops `role`;
  * the checksum column list equals `bookings`' actual columns at revision 0006;
  * the amenity whitelist CHECK rejects unknown codes, and the migration's array equals
    `AMENITY_CODES`;
  * the permission preflight stops when the role does not own a table that will be
    altered.

### B.3 Calendar

**Shared data contract.** One endpoint serves every view:

`GET /api/v1/calendar?start=YYYY-MM-DD&days=1..7[&room_id=…]`

```jsonc
{
  "timezone": "Asia/Kuwait",            // OFFICE_TIMEZONE
  "slot_minutes": 30,
  "days": [{ "date": "…", "is_working_day": true, "window": { "start_at": "…", "end_at": "…" } }],
  "rooms": [{ "id": "…", "name": "…", "capacity": 8, "amenities": ["display"], "is_active": true }],
  "bookings": [{
    "id": "…", "room_id": "…", "start_at": "…+03:00", "end_at": "…+03:00",
    "title": "…",            // "Private meeting" when masked (B.6)
    "booked_by": "…",        // null when masked
    "attendee_count": 6,     // null when unknown (historical bookings)
    "is_mine": false, "is_private": false
  }]
}
```

* **Bounded:** at most 7 days, and at most 50 rooms per response.
* **Views:**
  * **Resource Day View:** `days=1`, all active rooms as columns.
  * **Single Room Week View:** `days=7&room_id=`.
  * **Mobile Day/Agenda View:** the same data rendered as a list.
* `GET /availability` remains until the frontend has moved over, then it is retired.
  While it exists it applies the same privacy policy as this endpoint (B.6).
  * **Bridge (added 2026-12-06, before Slice 3):** an optional `room_id` gives one
    active room's day, with the room's stored name; an unknown or inactive room is
    `404`. Without `room_id` the response is unchanged: the HQ room, named by
    `ROOM_NAME`. It lets the multi-room booking screen show the selected room's own
    availability before `GET /calendar` exists. It adds no schema change, and
    `GET /calendar` is still the target for every calendar view.
* **Time zone:**
  * one office time zone for all rooms; no per-room time zones in V2;
  * all day and window computation stays server-side with `ZoneInfo`, reusing
    `schedule.day_bounds` and `operating_window`;
  * DST days can be 23 or 25 hours, so the frontend positions by the returned offsets,
    never the browser's time zone.
* **Shared booking modal:** a single component used by every view, Book Now and the
  finder. It always sends `room_id`. Server errors map to the same messages everywhere,
  and a 409 means "taken meanwhile".

### B.4 Smart Room Finder

`GET /api/v1/rooms/find?start_at=&end_at=&attendees=&amenities=a,b`

1. **Filter:** active rooms, `capacity >= attendees`, `amenities @> required`, and no
   overlapping confirmed booking (`NOT EXISTS`, using the same range expression as the
   constraint). The booking rules (A.6) are validated first.
   * `attendees` is the count the user enters. The finder is used **only for new
     bookings**; "find another room" for an existing booking depends on room moves,
     which are deferred (B.1, B.7).
   * The chosen count is carried through the shared modal and stored as the new
     booking's `attendee_count`. The server re-checks capacity at write time, under the
     room lock, so a capacity change between search and booking is caught.
2. **Rank:** smallest sufficient capacity, then name.
   * Persisted counts are **not** used to rank rooms in V2. Ranking by historical
     demand is a possible later refinement, not core.
   * Persisted counts do feed **seat analytics** (B.6): the average share of capacity
     used, computed only over bookings with a known count. The report always states how
     many bookings had no count, rather than estimating them.
3. **If nothing matches, offer bounded suggestions:**
   * **nearby times:** the same duration, starting within ±2 hours on the same day, on
     slot boundaries and inside the window; at most 3, closest first;
   * **partial amenities:** available rooms with enough capacity but missing some
     amenities; fewest missing first, each showing what's missing; at most 3.
4. The result is advisory. Creating the booking can still return 409, because the
   constraint is the guarantee.

### B.5 Google Calendar integration

**Connection:**

* One central, project-owned Google account, connected once by an admin through OAuth
  (web-server flow, offline access).
* Minimal scope: `calendar.events`, on one dedicated project calendar. The room is shown
  in the event's location.
* No attendees are invited, so Google sends no emails.

**Token storage:**

* The refresh token is stored **Fernet-encrypted**, in a single-row
  `calendar_integration` table:
  * the key comes from a new secret setting (`CALENDAR_TOKEN_KEY`);
  * `MultiFernet` supports key rotation;
  * access tokens are kept in memory only;
  * tokens are never logged.
* This requires adding `cryptography` as a dependency (separate approval).
* **Risk to verify:** Google issues refresh tokens that expire after 7 days to apps whose
  OAuth consent screen is "External" with publishing status "Testing". A durable
  connection needs "In production" status (possibly app verification for a sensitive
  scope) or an "Internal" Workspace app.

**Two counters per booking.** They serve different purposes and are kept separate.
What Google actually holds is tracked per event lifecycle, in `calendar_events` (below).

| Column | Meaning | Changes when |
|---|---|---|
| `bookings.calendar_generation` (int, default 0) | Which Google event **lifecycle** the booking is in. Part of the event ID. | A new lifecycle is needed (see below). Never on ordinary updates. |
| `bookings.calendar_revision` (bigint, default 0) | Version of the booking's **state**, for ordering. | Every change that affects the event (title, times, room, privacy, status), in the same transaction as the change. |

**Event IDs:** `mrb{booking_uuid_hex}g{generation}`, for example
`mrb3f2a…c9g0`.

* Google event IDs allow only `a`–`v` and `0`–`9`, 5 to 1024 characters. A UUID's hex,
  the letter `g` and a decimal generation all fit.
* The ID is deterministic, so a repeated insert is idempotent: a 409 "already exists"
  for our own ID is treated as "created", followed by a GET for its ETag and a
  conditional update.
* **Ordinary updates** keep the **same** event ID and patch that event. In V2 the only
  booking change after creation is Quick Extend's new end time. Editing title, room,
  attendees or privacy is deferred (B.7).
* **A new lifecycle increments the generation.** When a booking is cancelled, the delete
  targets the current generation's ID, and the generation is incremented in the same
  transaction.
* **Each generation has its own distinct ID, which is never reused.** The design does
  not depend on what Google does with a deleted event's ID. Google's documentation
  does not promise either way whether a deleted ID can be inserted again; observed
  behaviour is not treated as a guarantee. Distinct IDs keep an ended lifecycle's
  operations from ever addressing a newer lifecycle's event, whatever Google does.
* V1 cancellation is final, and reactivation stays **deferred** (B.7). The generation
  counter exists so that cancellation's identity is correct now, and reactivation can
  be added later under the rule in "Generation ordering" below.

**Transactional outbox.**

* `calendar_outbox` rows are written **in the same transaction** as the booking change.
  V1's `create_booking` commits inside the service, so the outbox row must be added
  before that commit.
* **Columns:**

  | Column | Meaning |
  |---|---|
  | `id` | Primary key |
  | `booking_id` | The booking |
  | `event_generation` (int) | **Which event lifecycle this operation is for.** Fixed when the row is written; part of the target event ID. |
  | `operation` (`upsert` \| `delete`) | **What to do with that generation's event.** Fixed when the row is written. |
  | `revision` (bigint) | The booking's `calendar_revision` when enqueued |
  | `state` | `pending` \| `done` \| `superseded` \| `failed`. There is no "in progress" state: whether work is under way is the **lane lease** (below). |
  | `attempts`, `next_attempt_at` | Retry bookkeeping for this row (backoff, at most 5 attempts). Separate from the lane's verification budget. |
  | `last_error` | A sanitised code, never a response body |
  | `created_at`, `updated_at` | Timestamps |

* **What writes what:** see "Desired-state transitions" below. Every transition is
  written in the same database transaction as the booking change itself.
* **An upsert carries no payload.** It is always built from the booking's *current*
  state when it is sent. A delete needs none: its target is fully determined by
  `booking_id` and `event_generation`.

**Sync state per event:** a table `calendar_events`, one row per **lane**, keyed by
`(booking_id, event_generation)`. Columns:

* `event_id`: `mrb{hex}g{generation}`;
* `etag`: the last ETag Google returned for the event;
* `synced_revision`: the booking revision Google is known to hold;
* `desired` (`present` | `absent`): what Google *should* hold for this lane;
* `lease_token`, `lease_until`: **the lane lease**, the only lease in the design
  ("Lane lease" below);
* `max_lease_until`: the latest `lease_until` ever issued on the lane;
* `verify_state` (`not_needed` | `stage_1` | `stage_2` | `verified` |
  `needs_attention`), `verify_after`, `verify_cycles`, `verify_failures`,
  `verified_absent_at`: absence verification (below);
* `created_at`, `updated_at`.

`CHECK (desired = 'absent' OR verify_state = 'not_needed')`: a lane that should exist is
never under absence verification.

This replaces the single `bookings.calendar_synced_revision` proposed earlier: sync
state belongs to an event lifecycle, not to the booking as a whole.

**Desired-state transitions.** One service function per booking change writes the
booking, its `calendar_events` lane and its outbox row together, **in one database
transaction**. If any part fails, none of it is written.

| Booking change | Booking row | Lane `(b, g)` | Outbox row |
|---|---|---|---|
| Create (confirmed) | `calendar_generation = g` (0 for a new booking), `calendar_revision = 1` | **INSERT** with `desired = 'present'`, `verify_state = 'not_needed'` | `(g, upsert, revision 1)` |
| Ordinary update (V2: Quick Extend) | `calendar_revision` + 1 | Unchanged: stays `present`. The UPDATE of the lane is guarded with `WHERE desired = 'present'`; zero rows matched aborts the transaction. | `(g, upsert, new revision)` |
| Cancel | `status = 'cancelled'`, `calendar_revision` + 1, `calendar_generation = g + 1` | **`desired = 'absent'`, permanently.** Verification starts after the delete (below). | `(g, delete)` |
| Reactivate | **Deferred** (B.7). If approved later: `status = 'confirmed'`, `calendar_revision` + 1; generation g+1 is already current. | INSERT lane `(b, g+1)` with `desired = 'present'`. Lane `(b, g)` stays `absent`. | `(g+1, upsert)`, held back by the generation-ordering rule (below) |

* **`absent` is final.** No code path changes a lane from `absent` back to `present`. A
  lifecycle that ends is never revived; a revived booking gets a new lane with a new
  event ID. The rule is enforced in the single service function, and the generic lane
  UPDATE statements are written so they can only set `absent`; a test asserts that no
  transition reaches `present` on an existing lane.
* **Lanes exist from the release of the Google slice onward** (B.8), whether or not an
  admin has connected Google yet. While the integration is `not_configured` or
  `needs_reauth`, nothing is sent and no attempt budget is consumed. Bookings created
  before that release have no lane; whether future ones get a lane when Google is first
  connected is open (B.10).

**Ordering: one lane per (booking, generation).**

1. **Lanes.** Operations are ordered and superseded only **within the same
   `(booking_id, event_generation)`**:
   * within a lane, a newer row supersedes older *pending upserts*. Only the newest
     state needs to reach Google.
   * a `delete` in a lane supersedes that lane's pending upserts. Creating or updating
     an event that is about to be deleted is pointless.
   * **A `delete` is never superseded or discarded by anything in a different
     (newer) generation.** The old lifecycle's event must still be removed, even
     though the booking has moved on to generation g+1. Otherwise a cancelled event
     would remain on the calendar.
   * Lanes of different generations target different event IDs, so they can't
     overwrite each other.
   * **No ordering between generations is claimed from claiming or locking.** See
     "Generation ordering" below.
2. **Lane lease: one authoritative lease for all work on a lane.** Upserts, deletes,
   absence verification and stale-insert cleanup all act on the same event, so they
   all use the **same lease, stored on the `calendar_events` row** of lane
   `(booking_id, event_generation)`. Outbox rows have no lease of their own; they keep
   only their `state`, `attempts`, `next_attempt_at` and `last_error`.
   * **Acquire, atomically,** in one short transaction:
     ```sql
     UPDATE calendar_events
        SET lease_token = :new_random_token,
            lease_until = now() + interval '120 seconds',
            max_lease_until = greatest(coalesce(max_lease_until, '-infinity'),
                                       now() + interval '120 seconds')
      WHERE booking_id = :b AND event_generation = :g
        AND (lease_until IS NULL OR lease_until <= now())
     RETURNING …
     ```
     PostgreSQL re-evaluates the `WHERE` against the latest row version when two
     workers race, so **at most one acquires**; the other gets zero rows and moves on.
     Candidate lanes are found with `FOR UPDATE SKIP LOCKED`, so workers do not queue
     behind each other. In the same transaction the worker reads the lane's due outbox
     rows and marks superseded ones (above).
   * **Required before every external Google request**, of any kind. No code path
     calls Google for a lane without holding its lease.
   * **A valid lease blocks every other claim**, whatever work the other worker wants
     to do. Outbox processing and verification can never run on one lane at once.
   * **Every completion and every release checks the token**:
     `… WHERE booking_id = :b AND event_generation = :g AND lease_token = :mine`.
     Zero rows means the lease was lost: the worker records nothing and stops.
     Release sets `lease_token` and `lease_until` to NULL.
   * **Expired leases are reclaimed** by the same `UPDATE`: once `lease_until` has
     passed, the next worker acquires with a new token, which invalidates the old
     holder's completions and rechecks.
   * The advisory lock in the earlier draft is dropped: the conditional `UPDATE` is the
     whole claim. (`pg_advisory_xact_lock` stays only in booking creation, B.9.)

   While workers honour their leases, no two act on the same event at once. A worker
   delayed past its lease is covered under "Stale inserts" below.
3. **Always send the latest state.** For an upsert, the worker reads the booking's
   current row and `calendar_revision` (R), and builds the payload from that with the
   central payload builder (below), which stamps R and g into the event.

**Generation ordering.**

* In V2, **a booking only ever has one generation with `desired = 'present'`, and it is
  never followed by another**, because reactivation is deferred. A cancelled booking's
  only live lane is its ended generation, which is `absent`. So there is no
  newer-generation event to order against, and no ordering guarantee is needed or
  claimed.
* **Required if reactivation is ever approved:** the `(g+1, upsert)` row is not
  claimable until lane `(b, g)` has `verify_state = 'verified'`. This is a condition in
  the claim query on database state, not a lock held across a request, so it does hold
  across workers and restarts.
  * If lane g reaches `needs_attention`, the new generation waits until an admin
    resolves it.
  * Even then, a stale write to generation g that lands **after** stage 2 can coexist
    with generation g+1's event. Only the drift audit catches it. Reactivation would
    therefore narrow, not eliminate, the chance of two events for one booking.

**Protection against stale workers.** Several independent layers:

1. **Recheck immediately before every external write.** In a short read transaction
   just before calling Google, the worker confirms:
   * **the lane lease is still held:** the lane's `lease_token` matches, and
     `lease_until > now() + 25 s` (the 20 s total deadline plus a 5 s margin);
   * **for an upsert, nothing changed:** the booking's `calendar_revision` is still R,
     and its `calendar_generation` is still g, with the booking not cancelled. If not,
     the worker sends nothing, releases the lease and lets the newer row run.
   * **for a delete:** only the lease is rechecked. Deleting an ended lifecycle is
     always correct, whatever the booking looks like now.
2. **Bounded requests: an enforced total deadline of 20 s per Google call.**
   * Per-phase timeouts alone do not bound a call: a server that trickles bytes can
     reset a read timeout indefinitely. So each call (DNS, connect, TLS, sending the
     request, and reading the whole response body) runs inside
     `async with asyncio.timeout(20)` (Python 3.12, already required). When it fires,
     the request is cancelled and its connection closed.
   * Inside that, the HTTP client also has per-phase limits (connect 5 s, write 5 s,
     read 10 s, pool 2 s), so the usual failures are reported sooner.
   * The access-token refresh is a **separate** call with its own 20 s deadline, made
     *before* the recheck in layer 1, so it never eats into the lease margin.
   * A timeout is a transient failure. For a write it means "**outcome unknown**": the
     request may still have been applied. An unknown insert is resolved by the 409 path
     (still confirmed), or by absence verification (cancelled).
   * The deadline bounds how long *we* wait, not when Google applies a request. That gap
     is why stale inserts are verified for (below).
3. **Conditional changes on Google's side with ETags.**
   * Every update sends `If-Match: <etag>`, using the ETag stored in `calendar_events`
     from the last successful write. Google applies it only if the event is unchanged
     since then, so a worker holding an outdated ETag cannot overwrite a newer write.
     **This fences updates only.** Inserts cannot be made conditional (see "Stale
     inserts" below).
   * The first creation is an insert with our deterministic ID, without `If-Match`. A
     409 (the event exists) leads to a GET to learn the current ETag and
     `mrb_revision`, then the normal conditional update.
   * **Deletes are sent without `If-Match`.** Removing an ended lifecycle's event is
     correct whatever its current content. 404 or 410 mean it is already gone, which
     counts as success.
4. **Reconciliation after HTTP 412 (Precondition Failed).** A 412 means Google's copy
   changed since our ETag. The worker never retries blindly, and it **never compares
   against the revision it captured at the start (R)**: the database may have moved
   on since then.
   * It does **one** GET of the event, then, in a short read transaction, reads the
     **latest** database state: the booking's `calendar_revision` (**Rdb**),
     `calendar_generation` and status, and the lane's `desired` and lease. From
     Google's copy it reads `mrb_revision` (**Rg**) and `mrb_generation`.
   * **Lane now `desired = 'absent'`** (cancelled meanwhile): no update is sent. The
     row is `superseded`; the lane's queued delete handles the event.
   * **Rg = Rdb, and `mrb_generation` = g:** Google already holds the latest state.
     Store the fresh ETag and `synced_revision = Rdb`, and mark the row `superseded`,
     with no write.
   * **Rg < Rdb, and `mrb_generation` = g:** Google holds an older state (another
     worker's earlier write, or a hand edit in Google Calendar). Rebuild the payload
     from the **latest** database state (revision Rdb), then retry **once** with the
     fresh ETag, but only after a **final pre-write check**.
     * **The final pre-write check** is a short database read immediately before the
       retry is sent. It confirms **all** of:
       * the lane's `lease_token` still matches this worker;
       * `lease_until > now() + 25 s`;
       * the lane's `desired` is still `present`;
       * the booking's `status` is still `confirmed`;
       * the booking's `calendar_generation` is still g;
       * the booking's `calendar_revision` is still **exactly Rdb**, the revision the
         retry payload was built from.
     * **If any of them fails, the retry is not sent.** The row is never marked
       synchronised or `done` on its behalf; nothing is recorded in `synced_revision`.
       Instead it yields under the existing outbox rules:
       * **revision advanced** (a newer upsert is already queued in the same lane): the
         row becomes `superseded`; the newer row stays `pending` and is processed
         normally, and it does its own reconciliation;
       * **lane `absent`, booking cancelled, or generation changed:** the row becomes
         `superseded`; the lane's queued delete handles the event;
       * **lease lost or under 25 s left:** the worker sends nothing, records nothing
         and stops; the row stays `pending` for the next lease holder, which starts
         again from the latest database state.
     * This check narrows the window but does not close it. A change committed after
       the check, while the retry is in flight, is not caught by it. That change has
       already queued its own outbox row (written in the same transaction), and that
       row performs the later reconciliation; the eventual-consistency model is
       unchanged.
   * **Rg > Rdb, `mrb_revision` missing or unreadable, `mrb_generation` ≠ g, or the
     GET returns 404/410:** Google's copy is not one this system could have written
     for this lane. It is **never marked synchronised**. No write is sent; the row
     becomes `failed` with error code `reconcile_revision_ahead`,
     `reconcile_revision_missing`, `reconcile_generation_mismatch` or
     `reconcile_event_missing`, and the health view lists it as needing attention.
     The admin's manual retry re-queues it after looking.
   * **A second 412 in a row:** back off, using the normal retry rules, rather than
     looping.
   * The extra GET and retry count toward the outbox row's attempt limit, so a conflict
     can't generate unbounded traffic.
   * **Limitation:** a hand edit in Google that keeps our `mrb_revision` is not undone
     until the booking next changes.
5. **Conditional completion.** After a success, a single transaction:
   * updates `calendar_events`:
     * **for an upsert:** `etag`, and `synced_revision` = the revision the payload
       actually sent was built from (R, or Rdb after a 412 retry that passed its final
       pre-write check), only if it is higher than the stored value;
     * **for a delete:** `etag = NULL`, and `verify_state = 'stage_1'` with
       `verify_after` (stale-insert mechanism 3). `desired` is already `absent`, set by
       the cancellation. There is no separate `deleted` column: "Google should not hold
       this event" is `desired = 'absent'`, and "confirmed gone" is
       `verify_state = 'verified'`;
   * marks the outbox row `done` and releases the lane lease,

   all guarded by the lane's `lease_token` still matching.

   If the lease was lost, nothing is marked done, and the next claim reconciles from
   the database and Google's ETag.

**Stale inserts: what cannot be prevented, and how absence is reconciled.**

*The limitation.* Google Calendar has **no conditional insert**: `If-Match` applies to
changes to an existing event, not to `events.insert`. The lease and the recheck (layer 1)
narrow the window, but they **cannot close it**. Nothing stops a worker that is delayed
*after* its final recheck: a paused process, a slow network, or Google applying a request
after the client has given up. The scenario:

1. Worker A holds the lease for lane (b, g). Its recheck passes (booking confirmed), and
   it starts inserting event `mrb…g{g}`.
2. A stalls. Meanwhile the booking is cancelled. The cancellation writes `(g, delete)`
   and marks lane (b, g) as **desired absent** (below).
3. A's lease expires. Worker B claims the lane and deletes the event: success, or 404
   because A's insert has not landed yet.
4. A's insert lands. The cancelled meeting now exists in Google Calendar.

Variants that must end the same way:
* A's insert succeeds and A crashes before recording it;
* B's delete returns 404 before A's insert arrives;
* a worker resumes long after its lease expired.

**The design therefore does not claim to prevent a stale insert.** It guarantees that
one is **detected and removed**, under the conditions stated at the end of this
subsection.

*The mechanisms:*

1. **The desired state is durable, and kept apart from the outbox.** The cancellation
   transaction sets lane (b, g) to `desired = 'absent'`, permanently ("Desired-state
   transitions" above). The database is always authoritative; Google is a downstream
   copy.
2. **Every lease is recorded on the lane.** Acquiring the lane lease, for any kind of
   work, also raises `max_lease_until` (the `UPDATE` in "Lane lease" above). This
   bounds when a well-behaved worker could still send a request: it sends nothing with
   less than 25 s of lease left, and each call ends within its 20 s deadline.
3. **A delete is not completion.** A delete answered with success, 404 or 410 marks the
   outbox row `done`, and sets the lane to `verify_state = 'stage_1'` with
   `verify_after = greatest(now(), max_lease_until) + 60 s`.
4. **Absence is verified in two stages.** Each **check** is one `events.get` of the
   lane's event ID, made only while holding the lane lease, like any other lane work:
   * **Absent** (404 or 410), **or present with `status = 'cancelled'`:**
     `stage_1` moves to `stage_2`, with `verify_after` 30 minutes later; `stage_2`
     moves to `verified`, sets `verified_absent_at`, and stops.
   * **Present and not cancelled** (a stale write landed): send one `DELETE`, increment
     `verify_cycles`, and return to `stage_1` with `verify_after` recomputed as in
     mechanism 3.
   * Stage 2 exists for badly delayed writes: a paused process, or Google applying a
     request late. Stage 1 alone assumes well-behaved delays.
5. **The inserting worker checks itself.** After any successful insert or update, before
   marking its row done, the worker re-reads the lane's `desired`. If it is now
   `absent`, the worker deletes the event it just wrote and sets `stage_1`. This fixes
   the scenario at once whenever the stale worker survives to see its own response.
6. **A crash after the insert, before local state was written.** The row is not done and
   the lease expires. The next claim reads the database:
   * **still confirmed:** insert, then 409 (exists), then GET the ETag, then a
     conditional update. The state is recorded.
   * **cancelled:** the lane's delete runs, then verification (mechanisms 3 and 4).

   No local state is needed to converge.
7. **Deleted event IDs.** The design does not rely on whether Google allows a deleted
   ID to be inserted again (see "Event IDs"). Mocked tests run every stale-insert
   scenario both ways: with Google answering such an insert with 409, and with it
   accepting the insert.

**Retry and verification budgets.** Two separate budgets, so that one cannot starve the
other:

| Budget | Counts | Limit | When exhausted |
|---|---|---|---|
| **Outbox attempts** (`calendar_outbox.attempts`) | Transient failures of that row's upsert or delete, including its 412 reconciliation GET and retry | 5 per row | Row → `failed`. For a **delete** row, its lane also → `needs_attention` (reason `delete_failed`) |
| **Verification failures** (`calendar_events.verify_failures`) | Transient failures of verification checks and the DELETEs they send (timeouts, 5xx, 429, rate-limit 403) | 5 per lane | Lane → `needs_attention` (`verify_failures_exhausted`) |
| **Verification cycles** (`calendar_events.verify_cycles`) | Times a check found the event present and deleted it | 3 per lane | Lane → `needs_attention` (`event_keeps_reappearing`), **without** sending more requests. Repeated reappearance means something keeps writing, which a person should look at. |

* **Not counted:** waiting while the integration is `needs_reauth` or the circuit
  breaker is open. No requests are sent then.
* **Permanent errors** (the "Permanent" rows of the classification table) put the lane
  straight into `needs_attention` (`permanent_error`).
* Backoff for verification failures uses the same rules as the outbox (exponential with
  full jitter, base 60 s, cap 6 h, honouring `Retry-After`).
* **One stale insert fits the budget with room to spare.** Stage-1 check finds the event
  (GET), deletes it (DELETE), cycle 1 of 3; the next stage-1 check finds it absent
  (GET); stage 2 confirms (GET); `verified`. That is 4 requests, 1 cycle and 0
  failures, and it still tolerates 5 transient failures and 2 more reappearances.
* **Outbound ceiling per cancelled lane:**
  * the outbox delete: at most 5 attempts;
  * verification: at most 3 × (GET + DELETE) for the cycles, plus 2 GETs to finish,
    plus 5 failed requests: **13 requests**;
  * typical case: 1 delete and 2 GETs.

**`needs_attention`: the terminal state, and how an admin recovers.**

* A lane in `needs_attention` gets no further automatic requests.
* The health view (below) shows the count, and for each lane the booking (masked as in
  the inspector), the generation, the reason code and when it happened. It never shows
  tokens or response bodies.
* Recovery, admin-only, each writing an audit event:
  1. **Re-verify:** resets `verify_failures` and `verify_cycles` to 0 and sets
     `stage_1` with `verify_after = now()`. The normal checks then run, with a fresh
     budget. At most 5 lanes per request. Refused while the integration is not
     `connected`.
  2. **Drift audit** (below), which deletes what it finds and re-verifies those lanes.
  3. **Acknowledge after a manual check:** the admin has confirmed in Google Calendar
     that the event is gone. Sets `verified` and records that it was resolved by hand.
     Reserved for cases the first two cannot fix, such as a permanent permission
     error.
* A `failed` outbox **upsert** row (the booking is still confirmed) is re-queued by the
  existing manual retry, with its attempts reset.

**Backstop: the manual drift audit (admin).**

* **What it scans:** `events.list` on the project calendar, filtered on our private
  extended property `mrb_managed=true`, with `showDeleted=false`.
* **Bounded window:** `timeMin` and `timeMax` chosen by the admin, within today − 30
  days to today + 90 days, and at most 60 days per run.
* **Bounded requests per run:**
  * at most **4 pages** of at most 250 events (so at most 1,000 events);
  * at most **10 deletions**. Further findings are not deleted in that run; their lanes
    are put into `stage_1` verification (re-created as `absent` if missing) for the
    normal sweep to handle;
  * at most one run every 10 minutes, admin-only, audited.
* **What it does with each event:** if its ID's lane is `absent`, has no lane, or is
  for an older generation than the booking's current one, it is deleted, and its lane
  goes to `stage_1` verification. If the lane is `present` but Google holds an older
  `mrb_revision`, an upsert is queued; the audit never writes event content itself.
* **Its result always states:**

  | Field | Meaning |
  |---|---|
  | `status` | `complete` or `incomplete` |
  | `window` | The `timeMin`–`timeMax` actually scanned |
  | `pages_scanned`, `events_scanned` | Counts |
  | `page_limit_reached` | Whether it stopped at 4 pages |
  | `more_results` | Whether Google returned a `nextPageToken` that was not followed |
  | `events_deleted`, `queued_for_verification`, `upserts_queued` | What it changed |
  | `errors` | Count and sanitised codes of failed requests |
  | `incomplete_reason` | `page_limit`, `request_error` or `deletion_limit`, when incomplete |

* **`complete` only if** every page in the window was read (no `nextPageToken` left), no
  request failed, and every finding was deleted within the run. Otherwise it is
  `incomplete`.
* **A partial scan is never reported as clean.** The UI says "No orphaned events found
  between {timeMin} and {timeMax}" only for a `complete` run, and always names the
  window. An `incomplete` run says what was not scanned and offers a narrower window.
  A `complete` run says nothing about events outside its window.

*Where reconciliation runs (Render Free).*
* Due verification checks run in the same **request-driven sweep** as outbox recovery:
  at most every 5 minutes, only while the service is handling traffic, at most 5 items
  per sweep (outbox rows and checks together).
* They also run on an admin's **re-verify** and **manual retry**, and in the **drift
  audit**.

*What is and is not guaranteed.*

| Property | Status |
|---|---|
| The app's own views never show a cancelled booking | **Immediate.** The database is authoritative. |
| Google Calendar mirrors the database the moment it changes | **Not guaranteed.** The sync is asynchronous by design. |
| A stale insert for a cancelled generation never happens | **Not guaranteed.** It cannot be prevented: there is no conditional insert. |
| A stale insert is removed if the stale worker survives to see its response | **Fast:** the worker's self-check (mechanism 5) deletes it in the same flow |
| A stale insert is eventually removed and absence verified | **Eventual and conditional.** Holds if (a) a sweep or manual action runs after `verify_after`, (b) Google is reachable within the verification budget, and (c) the stale write lands before stage 2 (about 30 min after the lane's last lease). |
| A stale write landing after stage 2 | **Caught only by the manual drift audit**, and only if it falls inside a scanned window. Not automatic. |
| A lane whose budget is exhausted | **Not repaired automatically.** It is `needs_attention` and visible in health until an admin re-verifies, audits or acknowledges it. |
| Removal during idle periods | **None.** A sleeping Render Free service runs no sweeps. A stale event can stay in Google Calendar until the next traffic or a manual action, which could be overnight or over a weekend. Keeping the service awake with an external pinger would change this, at the cost of instance hours (B.10). |

The exposure is limited: a stale event holds only the fields of the central payload
builder (below), for a meeting that was cancelled.

**Concurrency tests to add** (with Google mocked, including ETags and 412):

* An update racing a slow in-flight sync.
* A cancel racing an update: the delete for generation g must still run, after or
  instead of the upsert, never discarded.
* The desired-state transitions: create inserts a `present` lane; Quick Extend keeps
  it; cancel makes it `absent` in the same transaction as the outbox delete; no path
  sets an existing lane back to `present`; a failure in any part rolls back all three.
* Two workers claiming the same lane.
* A lease expiring mid-request (simulated): no write after a failed recheck.
* **412, worker captured R, database moved on to Rdb > R, Google holds R:** the row is
  **not** superseded; the payload is rebuilt from Rdb and, once the final pre-write
  check passes, sent once.
* **412 with Rg = Rdb:** superseded, no write, `synced_revision = Rdb`.
* **412 with Rg < Rdb, final pre-write check:**
  * **revision unchanged:** the retry is sent exactly once, and completion records
    `synced_revision = Rdb`;
  * **revision advanced** after the 412 GET but before the final check: the retry is
    not sent, the row is `superseded`, and the newer row stays `pending` and is then
    processed;
  * **generation changed:** the retry is not sent;
  * **booking cancelled, or lane `desired = 'absent'`:** the retry is not sent; the
    delete runs;
  * **lease lost, or 25 s or less left:** the retry is not sent, nothing is recorded,
    and the row stays `pending` for the next lease holder;
  * in every case, at most one retry is sent, and the extra GET and retry count toward
    the row's 5 attempts as before.
* **412 with Rg > Rdb, a missing revision, another generation, or the event gone:** no
  write, never marked synchronised; the row is `failed` with the matching
  `reconcile_*` code and appears in health.
* **412 after the booking was cancelled:** no update; the delete runs.
* **One lane lease:** an outbox upsert and an absence verification for the same lane,
  started together: exactly one acquires; the other makes no Google request.
* **Lease checks:** a completion or release with a stale token changes nothing; an
  expired lease is reclaimed with a new token, and the old holder's completion is
  refused.
* **Stale insert after a completed delete:** A inserts after B's successful delete.
  Stage-1 verification finds the event and deletes it; stage 2 confirms absence. Run it
  with Google mocked both to refuse re-insertion of a deleted ID (409) and to accept it.
* **Delete returning 404 before a delayed insert:** the same outcome.
* **An insert that succeeds, then a crash before the local state is written:** the next
  claim converges, both when the booking is still confirmed and when it was cancelled.
* **A worker resuming after its lease expired:** it sends nothing if the recheck fails;
  if it was already past the recheck, the self-check or verification removes its write.
* **The stale worker's self-check:** it sees `desired = absent` and deletes its own event.
* **One stale insert:** found, deleted and verified through both stages within the
  budgets (1 cycle, 4 requests).
* **Budgets kept apart:** a delete row that used 4 of its 5 attempts still gets a full
  verification budget.
* **Each `needs_attention` reason** (failures exhausted, event keeps reappearing,
  permanent error, delete failed): no further automatic requests; health reports it;
  re-verify resumes with a fresh budget.
* **A call that never finishes** (a server trickling bytes): cancelled at 20 s, counted
  as a transient failure, outcome treated as unknown.
* **Drift audit:** deletes an orphaned event of an ended generation; reports
  `incomplete` with `page_limit_reached` and `more_results` when a fifth page exists;
  never says "no orphaned events" for an incomplete run; respects the 10-deletion
  limit.

Each must end, **after verification has run**, with Google holding the latest revision
of the current generation and no event for an ended generation. These tests prove
eventual convergence when sweeps run, not immediate consistency.

**Central sanitised payload builder:** a single function builds every event.

* **Privacy:** it applies the shared privacy policy (B.6), with the viewer being
  "anyone who can see the project calendar".
* **Fields, and only these:**
  * `summary`: the title, or "Private meeting" when the policy masks it;
  * `location`: the room name;
  * `start` and `end`: times in UTC, with the office `timeZone`;
  * `extendedProperties.private`: `mrb_managed = "true"`, `mrb_revision` (the revision
    the payload was built from) and `mrb_generation` (g).
* No description, attendees, email address or booker identity is ever sent.

**Delivery, designed to minimise outbound requests:**

* **Immediately after commit:** one best-effort attempt in FastAPI `BackgroundTasks`,
  which must acquire the lane lease like any other work.
* **Recovery:** bounded batches of at most 5 items (outbox rows and due absence
  verifications together). Candidate lanes are found with `FOR UPDATE SKIP LOCKED`;
  each is worked on only after acquiring its lane lease ("Lane lease" above).
  * Triggered opportunistically by normal traffic, at most once every 5 minutes, guarded
    by a database timestamp.
  * Also triggered by an admin's manual retry.
  * There is no polling loop: Render Free has no worker or cron, and the service sleeps
    when idle.
* **Backoff:** exponential with full jitter (base 60 s, cap 6 h).
* **Attempt limit:** at most **5 attempts** per outbox row, then `failed`, shown in the
  health view. Absence verification has its own budget ("Retry and verification
  budgets" above).
* **Timeouts:** an enforced 20 s total per call, with per-phase limits inside it (layer
  2 above).
* **429 and 503:** honour `Retry-After`, bounded by the cap.
* **Errors are classified by HTTP status *and* Google's structured reason.** The
  `error.errors[].reason` and `error.status` fields of the JSON error body are read by
  one classifier, with unit tests for each case:

  | Response | Classification |
  |---|---|
  | 403 or 429 with reason `rateLimitExceeded`, `userRateLimitExceeded`, `quotaExceeded`, or status `RESOURCE_EXHAUSTED` | **Retry**, with backoff and `Retry-After`; counts as an attempt |
  | 403 with reason `dailyLimitExceeded` | **Retry** no earlier than the backoff cap (6 h); counts as an attempt |
  | 403 with reason `forbidden`, `insufficientPermissions`, `forbiddenForNonOrganizer`, `requiredAccessLevel`, or status `PERMISSION_DENIED` | **Permanent:** not retried; the row is `failed` and the integration shows `degraded` |
  | 403 with an unknown or missing reason | **Permanent**, so Google is never hammered; surfaced in health |
  | 400 | Permanent |
  | 401 | Refresh the access token once; if that fails, permanent |
  | 404 or 410 on a delete | Success |
  | 409 on an insert with our own ID | Created; GET the ETag, then a conditional update |
  | 412 on a conditional update (`If-Match`) | Reconcile against the **latest** database revision: one GET, then supersede, retry once, or fail with a `reconcile_*` code (layer 4, above) |
  | 5xx, timeouts, connection errors | Retry |

* `invalid_grant` while refreshing the token sets the integration to **needs_reauth**
  and pauses all sync until an admin reconnects, so nothing keeps hammering Google.
* **Circuit breaker:** after 3 consecutive transient failures, recovery pauses for 30
  minutes.
* **Bandwidth is not guaranteed.** A fixed retry count does **not** by itself keep the
  service within Render's limits. The design reduces traffic (about one small request
  per booking change, plus an hourly token refresh while in use), but actual outbound
  usage must be watched in Render's metrics.

**Health and manual retry:**

* Admin-only `GET /api/v1/admin/integrations/google`:
  * state: `not_configured`, `connected`, `needs_reauth` or `degraded`;
  * pending and failed outbox counts, and `needs_attention` lanes with their reasons;
  * time of the last success;
  * never tokens.
* `POST …/retry` re-queues failed outbox rows. It is bounded and writes an audit event.
* `POST …/lanes/reverify`, `POST …/lanes/acknowledge` and `POST …/drift-audit`: the
  `needs_attention` recovery and the drift audit above, each bounded and audited.

**`.ics` fallback:**

* `GET /api/v1/bookings/{id}.ics`, for the booker's own booking (RFC 5545).
* The UID is derived from the booking ID. Its fields come from the shared privacy
  policy (B.6), with the booker as viewer.
* It works with no Google connection.

### B.6 Additional product features

* **Book Now.**
  * It starts at the **next valid `SLOT_MINUTES` boundary after the current time**,
    computed by the server in the office time zone when the request arrives. It never
    trusts the browser's clock.
  * The start is therefore never in the past, and **the existing no-past-start rule is
    kept unchanged**. The price is that a booking may start up to one slot later than
    "now".
  * If that boundary is outside the working day or office hours, Book Now offers the
    next bookable slot instead.
  * Default length: one slot, then validated with the unchanged `validate_booking_time`.
    Book Now uses the shared modal.
* **Quick Extend.**
  * The booker extends their own current or upcoming booking by one slot.
  * It uses `UPDATE end_at`, with the exclusion constraint deciding conflicts.
  * From Slice 5 onward, an outbox upsert is queued in the same transaction.
  * **V1 conflict:** `validate_booking_time` refuses any interval whose start is in the
    past, so it would refuse to extend a meeting that is already running. Extension
    needs its own rule, which validates:
    * the new end: slot boundary, office hours, working day, and the maximum durations
      measured from the original start;
    * that the booking is still confirmed and has not yet ended;
    * that the new end is after the old end.

    It does not re-check the original start.
* **Private meeting masking (a security requirement).**
  * New column `bookings.is_private boolean NOT NULL DEFAULT false`.
  * **Who sees what:**
    * the booker sees everything about their own booking;
    * other employees, kiosks, Google events and anything else not addressed to the
      booker see "Private meeting", the times and the room, and **no title, booker
      identity or description**;
    * admins see the booker and times, but not the title or description (B.10, #6).
  * **Enforced on the server, by one shared policy.** A single function decides, for
    a booking and a viewer, which fields may be shown. Every serializer that returns
    booking data calls it; no route builds its own masking, and the frontend is never
    trusted to hide anything. It applies to:
    * the calendar API (B.3);
    * **the legacy `GET /availability`**, which today returns `title` and `booked_by`
      for every booking (A.7). It uses the policy for as long as it exists;
    * `GET /bookings/mine` and `GET /bookings/{id}` (own bookings only, so the booker
      rule applies);
    * the kiosk, the booking inspector, the health view, drift-audit results and
      audit-log details;
    * the Google payload builder and the `.ics` export (B.5);
    * any future employee-facing route or export that returns booking data.
  * Error messages never name another booking's title or booker (V1's 409 text is
    already generic and stays so).
  * **Order of release:** private bookings cannot be created until the policy is in
    place on **every** route above that exists at that time, including
    `/availability`, and tested. Until then `POST /bookings` refuses `is_private` as an
    unknown field, as it does today.
  * **Tests:** with a private booking by employee A, employee B gets no title, booker
    or description from any route that returns booking data; A gets everything; an
    admin gets the #6 view. A test enumerates the registered routes that return
    booking data and fails if one is not covered by the privacy test.
* **Admin audit log.**
  * Append-only `audit_events`: `id`, `occurred_at`, `actor_employee_id`, `action`,
    `entity_type`, `entity_id`, and `details` (sanitised jsonb, with no tokens or
    descriptions).
  * A trigger rejects `UPDATE` and `DELETE`.
  * Covers room changes, admin cancellations, role changes, integration
    connect/disconnect and manual retries.
* **Booking inspector drawer (admin).** Room, times, booker, status, created and updated
  times, calendar-sync state and audit history, with masking respected.
* **Basic room analytics (admin).**
  * Per room: utilisation (booked minutes as a share of window minutes), number of
    bookings, cancellation rate and busiest hours.
  * **Seat utilisation** (`attendee_count / capacity`) is computed only over bookings
    with a known count. Each report states how many bookings in the period had no
    count. Unknown values are never estimated.
  * SQL aggregates on demand, over at most 90 days.
* **Live room kiosk.**
  * A read-only page per room showing the current and next booking and free/busy.
  * It authenticates with a per-room kiosk token, stored hashed and revocable, not an
    employee session.
  * Private bookings are masked.
  * It polls at most once a minute, **and only during office hours**. Polling around the
    clock would keep Render (750 free instance-hours a month) and Neon compute awake.
* **Cold-start experience.**
  * The page shell shows a "waking up the server" state while API calls are slow, with
    bounded retries.
  * Limitation: the first HTML request itself waits for the spin-up, because the same
    service serves the frontend. Fully fixing that would mean hosting the frontend as a
    separate static site, which is outside the core scope.

### B.7 Deferred (outside V2 core unless explicitly approved)

* Moving an existing booking to another room, and editing its title, attendee count or
  privacy (rules for a future move: B.1)
* Reactivating a cancelled booking (rule it would need: "Generation ordering", B.5)
* Ranking finder results by historical demand
* Hosting the frontend as a separate static site (the full cold-start fix)
* Re-syncing existing Google events when a room is renamed (B.10)
* Recurring bookings
* QR check-in
* Automated no-show release
* Availability watchlists
* Personal iCal feeds (beyond the single-booking `.ics` download)
* Advanced maintenance workflows

### B.8 Implementation slices

**Slice 1: the multi-room data foundation, with no visible change for users.**

* Migrations 0005 to 0008 (B.2), with the `room_id` default kept.
* The `Room` model.
* `POST /bookings` accepts an optional `room_id`, defaulting to HQ Room. Inactive rooms
  are refused, with the `FOR SHARE` lock.
* It also accepts an optional `attendee_count`; when given, it must be from 1 to the
  room's capacity, checked under the same lock, and it is refused while the room's
  capacity is unknown (B.1). It becomes required only when the V2
  booking modal ships (B.1).
* The overlap pre-check, the advisory lock and the conflict detection become
  room-scoped (B.9, items 1 to 3).
* A read-only `GET /api/v1/rooms`. Contract (decided by the owner on 2026-12-05):
  * any signed-in employee, with no role check; `401` when not signed in or when the
    employee is deactivated;
  * the active rooms only, the HQ room included while it is active; `[]` when none is;
  * each room as the existing `RoomRead`, unchanged: `id`, `name`, `capacity` (`null`
    while unknown), `description`, `amenities` and `is_active` (always `true` here);
  * ordered by `lower(name)`, then `id`;
  * no query parameters and no pagination; other methods get `405`.

  Not part of it, and left to their slices: creating, editing and deactivating rooms,
  and listing inactive rooms, in admin room management (Slice 2, B.1); the calendar's
  room list and its marker for inactive rooms (Slice 3, B.1 and B.3); the Smart Room
  Finder, `GET /api/v1/rooms/find` (Slice 4, B.4).
* `/availability` is limited to the HQ room. Its `room_name` still comes from
  `ROOM_NAME` in this slice (B.9, item 5).
* Test fixtures handle the migration-seeded HQ room (B.9, item 6).
* Migration up/down tests, the concurrency tests from B.2, and updates to the expected
  Neon fingerprint.
* The guarded upgrade script for Neon (B.2, B.9 item 4).

**Status (2026-12-05), on this branch only:**
* **Done in Slice 1A:** migrations 0005 to 0008, with the `room_id` default kept; the
  `Room` model; test fixtures for the seeded HQ room (B.9, item 6); the migration
  up/down tests; PostgreSQL 18 in local Docker.
* **Done in Slice 1B:** the optional `room_id` and `attendee_count` on `POST /bookings`,
  with the `FOR SHARE` lock and the capacity rules; the room-scoped pre-check, advisory
  lock and conflict detection (B.9, items 1 to 3); `/availability` limited to the HQ
  room, with `room_name` from `ROOM_NAME` (B.9, item 5); the room concurrency tests
  that do not need later slices (B.2).
* **Done after Slice 1B:** the read-only `GET /api/v1/rooms`, with the contract above,
  and its tests.
* **Added for the multi-room booking screen (2026-12-06):** the optional `room_id` on
  `GET /availability`, a backward-compatible bridge (B.3), with its tests. Without
  `room_id` the response is unchanged. No migration; the schema target stays 0008.
* **Local result on this branch (2026-12-05)**, with all of the above, on a throwaway
  PostgreSQL 18.7 container: the full backend suite, 1113 passed, 1 skipped (symbolic
  links unavailable on Windows) and 0 failed. Not run in CI (there is none) or against
  Neon. This verifies the code locally; it does not make the branch ready for
  production.
* **Still to do in Slice 1:** proving `CREATE EXTENSION btree_gist` on a disposable
  Neon branch; the guarded upgrade script and the updated Neon fingerprint (B.2, B.9
  item 4). This branch is not deployed: its booking code needs revision 0008, and Neon
  is at 0004.

Preconditions:
* Met: the Neon inspection (A.4) shows `btree_gist` is available as a trusted extension,
  and the role has `CREATE` on the database and on `public`.
* Still to do: prove `CREATE EXTENSION btree_gist` on a disposable Neon branch.
* Owner decisions before implementation (all four decided on 2026-12-04, B.10):
  * #1, the initial room's name and capacity, and #2, the amenity list (B.1);
  * #5, whether one employee may hold overlapping bookings in different rooms. It
    decides whether Slice 1's `POST /bookings` refuses or allows such a booking. The
    UI warning, if any, belongs to Slice 3;
  * #9, PostgreSQL 18 locally and in CI, before the migration tests.
* Before the **production rollout** only (not before local implementation and
  testing): #10, the migration schedule.

**Later slices.** Each slice is approved separately before it starts; a slice does not
begin while the previous one has open review findings.

| Slice | Contents | Depends on | Owner decisions needed (B.10) |
|---|---|---|---|
| **1** | Multi-room data foundation (above) | — | #1, #2, #5 (API behaviour), #9. Not #10: that is needed only before the production rollout. |
| **2** | Migration 0009 (`employees.role`); admin room management (create, edit, deactivate); **admin audit log**; booking inspector without sync state | 1 | #3 |
| **3** | Calendar API and views; the V2 booking modal with room choice and a required `attendee_count`; **private meeting masking**, enforced by the shared server-side policy on every route, `/availability` included, before private bookings can be created (B.6); the cold-start "waking up" state | 2 | #4, #5 (UI warning only), #6 |
| **4** | **Smart Room Finder**, **Book Now**, **Quick Extend** | 3 | — |
| **5** | **Google Calendar**: connection and token storage, outbox, lanes and verification, health, re-verify, drift audit; sync state in the inspector; `.ics` download (it needs no Google connection and could ship earlier on its own) | 4 (for Quick Extend upserts) | #7, #8, #11, #12, #13 |
| **6** | **Basic room analytics** | 3 (needs `attendee_count`) | — |
| **Not scheduled** | **Live room kiosk.** Recommended to defer: it adds a second way to authenticate (kiosk tokens), and its polling keeps Render and Neon awake during office hours. | — | #14 |

Slice 5 is the largest and riskiest. It is recommended as its own approval, after
Slices 1–4 are in production. Everything in B.7 is outside these slices.

### B.9 Contradictions with the V1 architecture (found in review, resolved above or here)

Each item was verified in the code.

1. **The overlap pre-check is global.** `service.has_conflict` ignores rooms, so once a
   second room exists it would wrongly refuse a booking in another room. It must filter
   by `room_id`. **Resolved in Slice 1B:** `has_conflict` filters by `room_id`.
2. **The booking advisory lock is global.** `create_booking` takes one fixed lock,
   `CREATE_BOOKING_LOCK = 0x4D52424B`, so all booking requests take turns. That is
   correct with several rooms, but unnecessarily serial. Use a per-room key derived from
   `room_id`. The exclusion constraint stays the guarantee.
   **Resolved in Slice 1B:** the lock is `pg_advisory_xact_lock(0x4D52424B, key)`, a
   two-part key whose second half is a 32-bit BLAKE2b hash of the room's id, so only
   requests for the same room take turns. Two-part keys never collide with V1's
   one-part lock; two rooms sharing a hash would only take turns.
3. **Conflict detection names the old constraint.** `_is_overlap_violation` falls back to
   matching the text `ex_bookings_no_overlap`. SQLSTATE `23P01` already covers the new
   constraint, but the text fallback must name `ex_bookings_room_no_overlap`, or be
   removed. **Resolved in Slice 1B:** the text fallback is removed. A conflict is
   SQLSTATE `23P01` with the constraint name `ex_bookings_room_no_overlap`, or with no
   name reported; any other integrity error is re-raised, never answered with `409`.
4. **`migrate_neon.py` only works on an empty database.** Its preflight refuses any
   existing table, so it cannot apply V2 migrations to production. A new guarded upgrade
   script is required (B.2).
5. **HQ room name vs `ROOM_NAME`.** The migration cannot read settings, so it stores a
   fixed name. If `/availability` switched to the database name in Slice 1, the
   schedule's header would change from today's configured name, which contradicts "no
   visible change". So Slice 1 keeps `ROOM_NAME` for display, and the owner chooses the
   backfill name.
6. **Test isolation with a seeded room.**
   * The fixtures run `TRUNCATE employees, login_throttles CASCADE`. That empties
     `bookings`, which references `employees`, but **not** `rooms`, which is only
     referenced.
   * Good: the HQ room seeded by the migration survives between tests.
   * Bad: rooms created by tests would leak into later tests.
   * Cleanup must delete every room except the fixed HQ UUID, and reset its fields.
7. **Quick Extend vs the no-past-start rule.** It needs its own validation (B.6). Book
   Now now complies with the rule (B.6).
8. **Event IDs and V1 cancellation.** V1 cancellation is final, with no reactivation,
   and V2 keeps it that way (reactivation is deferred, B.7). The generation still
   matters now: it gives each lifecycle a distinct event ID and its own lane, so a
   cancelled lifecycle's delete and verification never address another lifecycle's
   event (B.5).
9. **`create_booking` commits inside the service.** The outbox row (B.5) must be added in
   that same transaction, before the commit, not afterwards in the route.
10. **No contradiction: roles.** `get_session_employee` loads the employee row, with
    `is_active`, on every request. A `role` column added to that row takes effect
    immediately, including on demotion, as B.1 states.

11. **Withdrawn from an earlier draft: the amenities CHECK.** It needed a subquery,
    which PostgreSQL forbids in CHECK constraints. It is replaced by the
    array-containment whitelist (B.1).
12. **V1 exposes every booking's title and booker.** `GET /availability` returns
    `title` and `booked_by` for all bookings to every signed-in employee (A.7). Private
    meetings therefore need the shared server-side policy on `/availability` as well
    as on the new calendar API, before any private booking can exist (B.6). For the
    same reason, a code-only rollback after private bookings exist must target a
    privacy-aware version; an unmodified pre-privacy V1 build is never redeployed
    then (B.2, Rollback).

### B.10 Unresolved decisions (owner)

Each is needed before the step that depends on it. Decided items stay listed, marked
**Decided**.

| # | Decision | Recommendation in this spec | Needed before |
|---|---|---|---|
| 1 | The initial room's stored name and capacity | **Decided (2026-12-04):** `HQ Meeting Room` (the production `ROOM_NAME`); capacity NULL ("unknown") until an admin sets it, allowed for this room only; other rooms 1 to 500 (B.1) | Migration 0006 |
| 2 | The amenity whitelist (codes) | **Decided (2026-12-04):** the five codes of B.1's whitelist CHECK | Migration 0006 |
| 3 | Lowering capacity below future bookings' known attendee counts: refuse, or warn | Warn and flag; never cancel | Slice 2 |
| 4 | Cut-over from the V1 booking path (no `room_id` or `attendee_count`) to a required `attendee_count` | When the V2 booking modal ships | Slice 3 |
| 5 | May one employee hold overlapping bookings in different rooms? | **Decided (2026-12-04):** allow; a UI warning in Slice 3 | Slice 1 (API behaviour); the warning in Slice 3 |
| 6 | What admins see of private meetings | Booker and times; no title or description | Slice 3 |
| 7 | Google OAuth: an "External" app in production status (possibly needing verification), or an "Internal" Workspace app | Must avoid the 7-day refresh-token expiry of "Testing" | Slice 5 |
| 8 | New runtime dependencies: `cryptography` (Fernet), and the HTTP client for Google: a Google client library, or `httpx` (today only a **dev** dependency, so it would have to be promoted) | `cryptography`; `httpx`, promoted to a runtime dependency | Slice 5 |
| 9 | Local and CI PostgreSQL 16 → 18 for parity with Neon | **Decided (2026-12-04):** 18. Local Docker moved in Slice 1A; CI, when added, uses 18 | Before Slice 1 migration tests |
| 10 | Schedule for the production migration (a brief `ACCESS EXCLUSIVE` lock) | Outside office hours, after a dry run on a Neon branch | Production rollout |
| 11 | Accept that Google Calendar may lag, and keep a stale cancelled event, while the Render Free service is idle; or keep it awake with an external pinger, which uses instance hours and keeps Neon compute active | Accept the lag, and rely on the request-driven sweep, re-verify and drift audit | Slice 5 |
| 12 | When Google is first connected, create lanes for future confirmed bookings made before Slice 5 (an initial sync), or sync only bookings changed afterwards | Initial sync of future bookings only, bounded and run by the admin | Slice 5 |
| 13 | When a room is renamed, re-sync the location of its future events (one upsert each), or leave existing events as they are | Leave them (listed in B.7); only new and changed bookings show the new name | Slice 5 |
| 14 | Defer the live room kiosk beyond V2, or build it as Slice 6 | Defer | Slice 6 planning |
| 15 | A data-preservation strategy that would allow a refused full schema downgrade (after multi-room data, attendee counts or admin assignments exist) | None: use a code-only rollback. Define a strategy only if a downgrade is ever genuinely needed. | Any refused full schema downgrade (0009, 0008, 0007 or 0006) |
