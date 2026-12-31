# Atrium master product roadmap

**Status of this document:** the authoritative record of Atrium's product scope,
decisions, current state and remaining work. Created 2026-12-12; last updated 2026-12-14
for the production release of `42fc1e7`, the initial production setup and Google Calendar
going live, and for the README restructure (technical detail moved to
`docs/REFERENCE.md`). On 2026-12-23 only the repository facts were brought up to date
(the release history in section 9, the branch tip and latest CI run in section 12.1, the
document index in section 12.4, and rules 15 and 18 in section 16), and personal and production-specific identifiers were
replaced with neutral wording; no production status was re-checked then. Procedures and
detailed evidence stay in the records listed in section 12.4. On 2026-12-31 section 18
and one row in section 12.4 were added to link a proposal document, and section 18 was
refined the same day; no status, decision or verified fact was changed then. Later on
2026-12-31 a development checkpoint for the unmerged feature branch was recorded (section
12.5), the future design workstream I and decision D18 were added (sections 4.4, 11, 11.2
and 13), and D9's row was brought up to date; **no production status was changed or
re-checked**, and nothing recorded for 2026-12-14 was altered.

**Keeping it true:** update it in the same change as any work that alters a status, a
decision or a verified fact. Never raise a status beyond the evidence its label requires.
Where a record and the code disagree, the code and its tests win for what exists, and the
disagreement is recorded in section 10.4.

## At a glance (2026-12-14)

This section and section 12.2 record what was observed or reported up to 2026-12-14.
Nothing in production has been re-checked since. The current state of registration,
Google Calendar sync and its seven-day token requires owner verification.

**Delivered and running.** Production runs the `42fc1e7` application (PR #3) at schema
0012 on Render Free, Neon and Brevo. The first Office Administrator and the four rooms are
provisioned. UX Batches 1–2 and the UX audit fixes F02, F03 and F04 are included. Google
Calendar sync is **on**: health reports `calendar_sync: ok`, and the owner checked by hand
that a booking appeared in the shared calendar and disappeared when it was cancelled.
Details: sections 5–7, 9 and 12.2.

**Current operating decisions.** Registration is temporarily **on** (observed 2026-12-14),
by the owner's decision, until the supervisor has evaluated Atrium; the onboarding policy
is still open (D15). Google
Calendar runs with an OAuth app in **Testing**, so its access must be renewed about every
seven days until a permanent arrangement is decided (D7, D17). Classroom's
capacity stays unset until real values are entered (D1). Find a Room is cancelled
(section 4.3). Booking editing is a future enhancement only (B7, section 11.1). Render Free
cold starts are accepted; Northflank is not approved (D16).

**Open.** The decisions in section 13, the remaining steps of phases 2 and 5–7 (section
14) and the V2 scope criteria in section 15.1. Section 15.2 is met for the deployed
milestone; **V2 as a whole is not complete.**

**Later development, not in production (2026-12-31).** A feature branch,
`feat/atrium-ux-foundations` at `43a7e51`, holds UX corrections and calendar-sync
reliability work. It is pushed, **not merged and not deployed**, and changes nothing
above. Details and its local evidence: section 12.5.

---

## Status and evidence labels

Every feature row carries one status and the strongest evidence that exists for it.

| Status | Meaning |
|---|---|
| **Implemented** | Built end to end for its stated scope (backend, frontend where relevant, tests) |
| **Partial** | Some of the stated scope exists; the rest is listed under remaining work |
| **Pending** | Approved or required, not built |
| **Out of scope** | Explicitly deferred or excluded by a recorded decision; not to be built without a new decision |
| **Future enhancement** | Not part of the current V2 deliverables. Accepted by the owner for planning and design only; **not approved for implementation** and given no delivery date. Implementation needs a later decision after its design phase |
| **Decision required** | Cannot proceed until the owner decides |

| Evidence | Meaning |
|---|---|
| **Code** | Read in the source at the commit named in section 12 |
| **Local tests** | Automated tests on a developer machine or in GitHub Actions CI (marked "CI") against disposable databases |
| **Mocked integration** | An external service (Google, Brevo, SMTP) replaced by a fake in tests |
| **External verification** | Checked against the real third-party service |
| **Production** | Observed on the live Render service with the live Neon database |

A database table or an endpoint is never, on its own, evidence that a feature is
complete. "Owner-reported" marks a fact the owner ran and reported, which no tool in the
repository observed. "Historical project context" marks a decision from the owner's
earlier project conversations (HAAC Projects 0.1 to 0.3), restated by the owner and not
held in Git (section 17).

---

## 1. Product vision

Atrium is an internal meeting-room booking platform for one office (time zone
`Asia/Kuwait`). Employees see every room's schedule, book a room in a few steps and manage
their own bookings. An Office Administrator runs the rooms, monitors usage and can step
in on any booking; every administrative change is recorded in an audit trail. Bookings
can optionally appear on a shared Google Calendar.

Principles that have held through every cycle:

* **The database is the authority.** Double booking is prevented by a PostgreSQL
  constraint, not by the interface. The server decides.
* **Nothing is fabricated.** Unknown values (a room's capacity, a historical attendee
  count) stay unknown and are shown as such; no default is invented.
* **History is kept.** Bookings are cancelled, never deleted. Rooms are deactivated,
  never deleted. Audit rows are never edited.
* **Free-tier hosting** (Render Free, Neon Free, Brevo Free) shapes the design: no
  background workers beyond the API process, no keep-alive pinging, cold starts
  explained to the user.
* **Verification is labelled honestly.** Mocked is never presented as real; local is
  never presented as production.

## 2. Original requirements

### 2.1 Origin

Atrium began (commits from 2026-11-29) as a booking system for **one** HQ meeting room:
employee authentication, a booking API with a database-level overlap guarantee, and an
employee web interface. V1 was hardened over many review cycles and deployed to Render
and Neon on 2026-12-02 to 2026-12-04 (commit `2e2b867`, revision 0004).

### 2.2 V2: multi-room operations platform

`docs/V2_SPEC.md` (draft, 2026-12-04 to 2026-12-06) defined V2 and is the source of the
original goals below. It does **not** describe what was built: its migration numbering
and Google Calendar design were superseded (section 10.4).

| Slice | Original content | Outcome (section 5) |
|---|---|---|
| 1 | Multi-room data foundation: `rooms`, `room_id`, `attendee_count`, room-scoped overlap constraint | Implemented (0005 to 0008) |
| 2 | Roles, admin room management, admin audit log, booking inspector | Implemented except the inspector drawer (0012) |
| 3 | Multi-day calendar API and views, V2 booking modal, private-meeting masking, cold-start state | Views, modal and cold-start state implemented on the per-day `/availability` endpoint; calendar API and privacy not built |
| 4 | Smart Room Finder, Book Now, Quick Extend | Not built; Room Finder redesigned as "Find a Room" (section 4.3), then **cancelled** on 2026-12-13 |
| 5 | Google Calendar sync | Implemented in a simpler design, G1.5 (section 7) |
| 6 | Basic room analytics | Partly implemented as utilisation (section 6) |
| — | Live room kiosk | Deferred |

### 2.3 Requirements carried by this roadmap

The required scope is the union of: the V2 slices that remain approved, the Office
Administrator scope of cycle 7 (`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`), and the room
and provisioning decisions of 2026-12-12. The Room Discovery decisions of 2026-12-12 were
cancelled on 2026-12-13 (section 4.3). Section 5 lists each item with its status.

## 3. Approved architecture

| Layer | Choice | Evidence |
|---|---|---|
| Frontend | React 19, TypeScript, Vite 6, TanStack Query 5, React Router 7, Tailwind 4; self-hosted DM Sans | Code (`frontend/package.json`) |
| Backend | FastAPI, async SQLAlchemy with asyncpg, Pydantic settings, Python 3.13 in the image | Code |
| Database | PostgreSQL 16 or newer; production Neon 18.7; `btree_gist` for the room-scoped exclusion constraint | Code; Production (0012 migrated) |
| Migrations | Alembic, linear chain 0001 to 0012, run **by hand**; never by Render; one transaction per upgrade | Code; Production |
| Hosting | One Render Free Docker web service serving both the built frontend and the API from one origin (`https://<service>.onrender.com`; the exact address is on the service's page in the Render dashboard) | Production (deploy record) |
| Email | Brevo HTTPS API in production (`MAIL_PROVIDER=brevo`); SMTP supported for local use | Code; Mocked integration |
| Calendar | Google Calendar sync to one shared calendar, design G1.5; enabled in production on 2026-12-14 | Code; Mocked integration; External verification (local rehearsal 2026-12-13); Production (manual check, owner-reported) |
| CI | GitHub Actions `.github/workflows/ci.yml` on `deploy/render-neon-brevo`: backend on PostgreSQL 16 and 18.7, frontend tests, type check, lint, build | Local tests (CI) |

Time handling: one office time zone; all day boundaries and booking windows are computed
on the server; times are stored in UTC and returned with the office offset.

## 4. Approved product and UX decisions

Each decision is listed with its date and source. Anything not listed here or in section
13 is not decided.

### 4.1 Rooms

| # | Decision | Date, source |
|---|---|---|
| R1 | Final room names: **Classroom, Meeting Room, Workspace, Focus Room** | 2026-12-09 (0010 names), 2026-12-12 (Focus Room) |
| R2 | The HQ room (fixed id `00000000-0000-4000-8000-000000000001`) is **Classroom**. **Local database:** capacity **20**, set through Admin (audited `room.update`, 2026-12-13); description intentionally empty. **Production:** capacity **not established**; it stays NULL ("Capacity not listed") until an administrator enters a real value. No number is invented | V2_SPEC B.10 #1; migration 0010; local read-only QA 2026-12-13 |
| R3 | **Meeting Room**: capacity 10; display, speakerphone, video conferencing, wheelchair access. "Large meeting table for leadership reviews and client meetings." | `scripts/seed_demo_rooms.py`; owner choice 2026-12-12 |
| R4 | **Workspace**: capacity 6; display, video conferencing, whiteboard. "Flexible room for team workshops and brainstorming." | same |
| R5 | **Focus Room** reuses the former **Huddle Room**'s capacity (**4**) and amenities (**display, whiteboard**). "Small quiet room for focused individual work and private calls." | Owner choice 2026-12-12 |
| R6 | Rooms are created **through the Office Administrator interface** (`POST /api/v1/admin/rooms`), which writes an audit row, **not** by a room-seeding migration. A migration would also insert rooms into production at the next Neon migration, without an audit row | Owner choice 2026-12-12 |
| R7 | Amenities are a fixed whitelist of five codes: `display`, `video_conferencing`, `whiteboard`, `speakerphone`, `wheelchair_access`. Changing it needs a migration | V2_SPEC B.10 #2; `app/rooms.py` |
| R8 | Rooms are ordered by name, ignoring case (Classroom, Focus Room, Meeting Room, Workspace). No custom order unless decided | `docs/REFERENCE.md` "Rooms" |
| R9 | Deactivating a room never cancels or moves its bookings; the HQ room cannot be deactivated | Cycle 7 |
| R10 | Lowering a room's capacity applies to new bookings only; existing bookings are never edited. (V2_SPEC B.10 #3 also recommended a warning about future bookings above the new capacity; it was not built) | Code `app/admin.py:134` |

### 4.2 Bookings

| # | Decision | Source |
|---|---|---|
| B1 | A booking covers `[start, end)`; back-to-back bookings are allowed | `docs/REFERENCE.md` |
| B2 | Overlap is prevented per room by the exclusion constraint `ex_bookings_room_no_overlap`; one employee **may** hold overlapping bookings in different rooms | V2_SPEC B.10 #5 |
| B3 | Always enforced: no start in the past; start and end on `SLOT_MINUTES` (30) boundaries; technical maximum `MAX_BOOKING_DURATION_HOURS` (8) | `docs/REFERENCE.md` |
| B4 | Company policies (office hours, working days, maximum length, advance limit) are **unconfirmed** and not enforced while unset. They stay environment variables, shown to admins read-only | `docs/REFERENCE.md` "Booking policies awaiting confirmation" |
| B5 | `attendee_count` is optional, 1 to the room's capacity; refused while the capacity is unknown. Historical bookings keep NULL; nothing is backfilled | V2_SPEC B.1 |
| B6 | Cancellation sets `status = cancelled`; rows are never deleted; an ended booking cannot be cancelled | `docs/REFERENCE.md` |
| B7 | **Editing or rescheduling is not part of V2.** Moving a booking to another room and editing its title, attendee count or privacy were deferred (V2_SPEC B.1, B.7); Quick Extend (end time only, Slice 4) was never built. The path stays cancel and rebook. **Accepted 2026-12-13 as a future enhancement for planning and design** (workstream H, section 11.1); **not approved for implementation; no delivery date** (D3). The room-move rules in V2_SPEC B.1 "Changing a booking" (one endpoint, lock order, capacity check, calendar revision) are inputs to that design | V2_SPEC B.1, B.7; UX audit P9; owner decision 2026-12-13 |
| B8 | Other employees see a booking's title, time and booker's name; never the booker's email or the description | `docs/REFERENCE.md` "Availability" |

### 4.3 Find a Room (Room Discovery): approved 2026-12-12, **cancelled 2026-12-13**

Cancelled by the owner on 2026-12-13: production has only four rooms, so a finder adds
little over the Day view. It is not part of V2 and not a release blocker. The decisions
below are a record only; reviving them needs a new owner decision.

The full record is `docs/ux/ROOM_DISCOVERY.md` (committed in `c10290c`); the original
proposal is held outside the repository by the owner, at
`atrium-ux-baseline\2026-12-12-room-discovery\PROPOSAL.md`, and the record
takes precedence over it. The record numbers its decisions D1 to D5; this document calls
them F1 to F9 (C15).

| # | Decision (cancelled) |
|---|---|
| F1 | A separate page at `/find` within the Room Schedule area (not a new navigation item), reached from a "Find a room" button, the empty-day and "no time left" notices, and after a 409. The search lives in the URL |
| F2 | Criteria: date, start time plus **duration** (30 min to 4 h), number of people, required amenities (all must be present). Results update as criteria change |
| F3 | Groups: Available; Available, check the fit; Busy at this time (with nearby times); Doesn't fit (collapsed). Rank: smallest sufficient capacity, then name (V2_SPEC B.4) |
| F4 | Rooms with unknown capacity appear **only** under "check the fit". A missing amenity is "Not listed", not proof of absence |
| F5 | When nothing fits: up to 3 nearby times within ±2 h, up to 3 rooms missing an amenity, and buttons that loosen the search. Rooms that are too small are never suggested |
| F6 | Booking opens the existing booking dialog pre-filled; afterwards the user stays on Find with a confirmation and "View in schedule" |
| F7 | Phase 1 is frontend-only: existing `GET /rooms` and per-room `GET /availability`, sharing the Day view's cache; booking through the existing endpoint, which stays the guarantee |
| F8 | Phase 2 (backend `GET /api/v1/rooms/find` and an employee-readable policies endpoint) starts **only after Phase 1 is implemented, tested and evaluated** |
| F9 | Out of scope for Find: multi-day search, rescheduling, recurring bookings |

### 4.4 Visual identity: Clay & Linen

Clay & Linen is Atrium's visual identity and its **default appearance**. Everything in
the table below is what every employee sees today, and it is the only appearance that
exists. On 2026-12-31 the owner accepted, **for design and prototyping only**, a future
direction in which each person may choose their own appearance (workstream I, section
11.2; D18). If that is ever built, Clay & Linen stays the default and the choice is
opt-in and per person; until then this section is unchanged.

| Element | Approved value (`frontend/src/index.css`) |
|---|---|
| Accent (terracotta) | `#9c4f38`; strong `#7f3e2d`; pressed `#6a3324`; soft `#faf1ec`; clay `#f1ded5` |
| Surfaces (warm linen, white) | canvas `#f6f1ea`; canvas-deep `#efe8df`; surface `#ffffff`; sunken `#fbf8f4`; lines `#e6dcd2` / `#8f8076` |
| Typography (dark charcoal) | ink `#352c27`; secondary `#6b5d56` |
| Availability and success (green) | `#2e6a4a`, soft `#e6f0ea` |
| Other states | warning `#8a5300`; danger `#a12a21`; info `#2e5874` |
| Booking states | booked: neutral fill `#e9e1d8`, edge `#7e7068`; yours: clay with terracotta edge and the word "Yours"; past/ended: flat with outline and "Ended" |
| Font | DM Sans variable, self-hosted (OFL; provenance in `src/assets/fonts/SOURCE.md`) |
| Logo | "Shared Table" mark (option A, approved): a long table with two seats each side, `currentColor`, with a lowercase "atrium" wordmark; same geometry in `public/favicon.svg` |
| App bar | 56px; on phones a fixed 56px bottom tab bar |
| Contrast | WCAG ratios documented beside the tokens; components use semantic token names only |

### 4.5 Interaction and accessibility decisions

* Day view: all active rooms side by side. Week view: one room, Sunday to Saturday,
  desktop and tablet only; phones always get the Day view as a one-room agenda.
* Date, room and view are kept in the URL.
* Current-time marker: a 2px terracotta line with a time tag in the axis.
* Room information popover: non-modal; capacity, description, amenities, "Book" and
  "Show week"; Escape closes it.
* Keyboard: free slots are one Tab stop; arrow keys move within and across rooms; Enter
  opens the booking form with focus in Title; Escape returns focus to the slot.
* Dialogs: native `<dialog>`, focus returned to the opener; the booking dialog cannot be
  dismissed while saving.
* Visible 2px focus ring; reduced motion respected; status shown by words and icons,
  never by colour alone; 44px touch targets on phones (UX Batch 1, merged in PR #3:
  section 10.2).

### 4.6 Google Calendar testing

| # | Decision | Source |
|---|---|---|
| GC1 | Real Google Calendar rehearsals use a **separate, spare Google account** (done: the 2026-12-13 rehearsal used one; production uses its own Cloud project and a dedicated calendar); the owner's **primary Google account is never used for testing**. The owner confirms the account and rehearsal calendar before any real Google action (phase 5, step 1) | Historical project context (section 17); restated by the owner 2026-12-13; consistent with `docs/REFERENCE.md` "Live testing uses a dedicated test account and calendar only" |

## 5. Complete feature inventory

"Code" evidence was read at `fb26e15`. Later frontend changes (UX Batches 1–2, F02–F04)
are in `42fc1e7`, checked by CI run `49147834964`. Earlier "Local tests (CI)" refers to
GitHub Actions run `48997730610` on `6a13f73`: backend 1533 tests in 41 modules passed on
PostgreSQL 16 and 18.7, none skipped; frontend 401 tests in 17 files, type check, lint
and build passed. The local backend run of 2026-12-12 is in section 12.3; the frontend
suite was not run locally at that checkpoint.

### 5.1 Employee experience (workstream A)

| Feature | Status | Evidence | Acceptance criteria | Remaining work | Depends on |
|---|---|---|---|---|---|
| Sign in / sign out | Implemented | Code; Local tests (CI); Production: smoke tests passed 2026-12-13 (DEPLOYMENT §9 step 11) | Generic error for wrong email or password; session cookie HttpOnly, Secure, SameSite=Lax; nothing in browser storage | — | — |
| Self-registration with email verification | Implemented; production state: temporarily **enabled** (`{"enabled":true}`, observed 2026-12-14) by the owner's decision, pending the supervisor's evaluation; the long-term onboarding policy is still open (D15) | Code; Local tests (CI); Mocked integration (Brevo, SMTP); owner-reported local registration through Gmail SMTP; **External verification, local (2026-12-13):** real Brevo delivery, registration, password setup, sign-in, and the used link refused on reuse (owner-reported browser results; database checked read-only); production check 2026-12-13, owner-reported (section 9) | No account until the emailed link is used; same answer for new and existing addresses; domain allowlist enforced; completion does not sign in; never creates an admin | Link reuse **not** tested in production (local only). The onboarding policy is undecided (D15) | D15 |
| Password reset | **Decision required** | Code: none ("Ask your administrator"); no admin tool either | — | Decide a procedure (D6) | — |
| Room Schedule, Day view | Implemented | Code; Local tests (CI) | All active rooms; free and booked slots; own bookings marked "Yours"; current-time marker; closed and past days handled; many-room layout (UX Batch 2) | — | — |
| Room Schedule, Week view | Implemented | Code; Local tests (CI) | One room, Sunday to Saturday; previous/next week; booking from any day | None; phones use the Day view by design | — |
| Find a Room (date, time, capacity, amenities) | **Cancelled** 2026-12-13 (section 4.3) | None in code | — | None: not part of V2 | — |
| Room information (capacity, amenities, description) | Implemented | Code; Local tests (CI) | Popover and room picker show capacity ("Capacity not listed" when unknown) and amenity labels | Classroom's real details (D1) | — |
| Booking creation and validation | Implemented | Code; Local tests (CI); hardened in `fb26e15` | Title 1–200, description ≤ 2000, attendees ≤ capacity; only free, future, on-grid times offered; 409 clears the time and refreshes; no double submit; cannot be dismissed while saving | Real-browser check of the forced-close case (accepted limitation) | — |
| Booking details | Implemented | Code; Local tests (CI) | Date, time, duration, room, booker, status, cancellation by office with reason; attendees, description and calendar state only for the owner | — | — |
| My Bookings: upcoming, past, cancelled | Implemented | Code; Local tests (CI) | Two views: "Upcoming" and "Past & cancelled" (cancelled bookings in the second, each with its status); grouped by date; empty state | Optional information-hierarchy polish | — |
| Cancellation by the booker | Implemented | Code; Local tests (CI) | Separate confirmation; ended bookings cannot be cancelled; slot frees at once; wording for a started booking (UX Batch 1) | — | — |
| Editing / rescheduling | **Future enhancement**: not in V2 (B7); accepted for planning and design, not approved for implementation | Code: no edit endpoint or UI | Set in the design phase (section 11.1) | Design phase for workstream H; implementation only after D3 | D3 |
| Responsive desktop, tablet, phone | Implemented | Code; Local tests (CI); Playwright screenshots of the UX branch at 375/768/1280/1440 px (Chromium only) | No horizontal page scroll; phone agenda and room picker; 44px phone targets | Real devices, Safari, Firefox and a screen reader untested | — |
| Session expiry and cold start | Implemented | Code; Local tests (CI) | Expired session returns to sign-in with an explanation, then back to the same page; slow-start notice and retries | — | — |

### 5.2 Booking integrity and room rules

| Feature | Status | Evidence |
|---|---|---|
| Per-room overlap prevention (exclusion constraint, per-room advisory lock, friendly 409) | Implemented | Code; Local tests (CI) including concurrency tests |
| Room deactivation racing a booking (room row `FOR SHARE` vs `FOR UPDATE`) | Implemented | Code; Local tests (CI) `test_a_booking_racing_a_deactivation_is_either_before_it_or_refused` |
| Booker and admin cancelling at once record one cancellation | Implemented | Local tests (CI) |
| Capacity check under the room lock | Implemented | Code; Local tests (CI) |

## 6. Admin mode (workstream C)

### 6.1 Role and authorization model

* Two roles in `employees.role`: `employee` (default, every registration) and `admin`.
* Every `/api/v1/admin` route requires `CurrentAdmin`: 401 signed out, 403 employee. A
  test fails if any admin route lacks the dependency.
* The role is read from the database on every request; a revoked role ends at the next
  request; a deactivated admin is signed out.
* No bootstrap: no route, request field, setting, default account or password grants
  admin. Roles change only outside the app, by one of two supported methods, each writing
  the role change and its audit row in one statement or transaction:
  `scripts/admin_role.py` for the local databases it accepts, and the owner-run SQL in
  DEPLOYMENT.md §12 for production.
* On 2026-12-12 the native local database (port 5432, refused by the tool) was promoted
  once by a one-off script following the same audited pattern. This is a historical
  exception, not a supported method (D14).

### 6.2 Admin features

| Feature | Status | Evidence | Acceptance criteria | Remaining work |
|---|---|---|---|---|
| All Bookings, with search and filters (dates, room, employee, status, text), paged | Implemented | Code; Local tests (CI) | Descriptions never listed; literal `%` and `_` in search | Booking inspector drawer not built (V2_SPEC B.6): Out of scope unless decided |
| Administrative cancellation with a reason | Implemented | Code; Local tests (CI) | Reason 3–300 characters; booker sees "Cancelled by the office" and the reason; 409 if cancelled or ended | No email to the booker (not required by any record; see UX audit F01, section 10.2) |
| Room creation and editing | Implemented | Code; Local tests (CI) | Unique name ignoring case; capacity 1–500 and cannot be removed; amenities from the whitelist; audited | — |
| Room activation / deactivation | Implemented | Code; Local tests (CI) | Optional reason; warns that bookings are kept; HQ room cannot be deactivated | — |
| Room utilisation | Implemented (narrower than V2_SPEC B.6) | Code; Local tests (CI) | Per room over office hours and working days, ≤ 92 days: bookings, booked and open minutes, share, average attendees | Cancellation rate and busiest hours not built (Out of scope unless decided). Utilisation applies today's office hours to the past |
| Audit trail | Implemented | Code; Local tests (CI) | One row per change in the same transaction; no-op edits write nothing; trigger refuses UPDATE and DELETE; operator changes shown as "Owner (operator tool)" | Database-role hardening (S9) |
| Read-only booking policies | Implemented | Code; Local tests (CI) | `GET /admin/policies` shows the rules in force | Policies themselves unconfirmed (B4) |
| Admin screens (tabs: bookings, rooms, utilisation, audit) | Implemented | Code; Local tests (CI) | Tab only for admins; `/admin` shows employees a notice and sends no admin request; sign-out clears admin caches; phone layout (UX Batches 1–2) | — |
| Role grant / revoke | Implemented **outside the app only** | Code; Local tests (CI) including the documented SQL run verbatim | Exact email; active account; audited; repeat is a no-op | In-app role management: Decision required (D4) |
| Employee management (list, deactivate, reactivate, create, reset password) | **Decision required** | Code: none. Deactivation is a direct SQL update (the 0003 trigger then ends sessions). No record defines employee-management screens: cycle 5 set the admin scope as rooms, bookings, cancellation and utilisation; V2_SPEC B.1 allowed admin grants only by an owner-run script | — | Decide scope (D4); until then, owner SQL procedures only |

### 6.3 Room provisioning status

| Environment | Rooms present | Status |
|---|---|---|
| Local `atrium_v2_registration` (read-only QA, 2026-12-13) | All four, active: Classroom (capacity 20; description intentionally empty), Meeting Room (10), Workspace (6), Focus Room (4) | **Provisioned locally** through Admin → Rooms: three `room.create` and two `room.update` audit rows; Meeting Room, Workspace and Focus Room match R3–R5. Not production evidence |
| Production Neon (2026-12-13) | All four, active: Classroom (existing; capacity unset, unchanged), Meeting Room (10), Workspace (6), Focus Room (4); no descriptions or amenities | **Provisioned** through Admin → Rooms by the first Office Administrator; three `room.create` audit rows verified; all four rooms shown in the Day schedule (owner-reported). Classroom's real details remain D1 |

A room is recorded as provisioned in an environment only after a read-only check of that
environment shows it.

## 7. Google Calendar integration (workstream D)

### 7.1 What was built: design G1.5

The fuller designs in V2_SPEC B.5 (outbox, lanes per generation, Fernet-encrypted token
in the database, admin health, drift audit, `.ics` export) were **not** built. What
exists:

| Area | Implemented behaviour | Evidence |
|---|---|---|
| Scope | One shared, project-owned calendar; scope `calendar.events.owned`; event holds title, room as location, times, and the booking id in private extended properties; no booker data, description or guests | Code |
| OAuth | `scripts/google_connect.py`, run locally: installed-app flow with **PKCE S256**, offline access, loopback callback; checks the calendar title and owner access | Code; Local tests (43) |
| Token storage | Refresh token in `.env` locally, a Render secret variable in production; OAuth client JSON as a Render Secret File; access tokens cached in memory per process; never logged; **not** stored in the database | Code |
| Event ids | Deterministic `mrb` + booking id hex; a repeated create cannot make a second event under that id | Code; Mocked integration |
| Duplicate prevention | 409 on create leads to a GET that must carry this booking's id; otherwise failed, never overwritten. Best effort: a duplicate cannot be ruled out completely | Code; Mocked integration |
| Create and delete | Written as desired state (`present` / `absent`) in the booking's own transaction (migration **0009**, `calendar_sync`); delete treats 404/410 as done (404 only if the calendar is readable) | Code; Mocked integration |
| Worker, leases, revisions | One asyncio worker per API process, polling every 15 s, batch 10; 180 s database lease claimed with `FOR UPDATE SKIP LOCKED`; outcomes recorded only by the lease holder and only for the same revision; one inline attempt per request (≤ 10 s) | Code; Local tests (multi-process) |
| Retries and backoff | 30 s, 1, 2, 5, 10, 15, 30 min, ±10 %; 8 attempts then `failed`; permanent errors fail at once | Code; Mocked integration |
| Retry endpoint | `POST /api/v1/bookings/{id}/calendar-sync`, owner only, resets attempts and bumps the revision | Code; Local tests |
| Room rename (0010) | Existing events keep the old room name as location until retried | Code; documented limit |
| F2, events deleted by hand | Every minute up to 5 upcoming synced events not checked within `GOOGLE_CALENDAR_CHECK_MINUTES` (60). Deleted: restored under the same id **only** with `GOOGLE_CALENDAR_RESTORE_DELETED=true` (default false), otherwise `failed` and health `degraded` | Code; Mocked integration; External verification in the local rehearsal (R5, R6, R6b) |
| F3, uncertain create (0011) | After a create with an unknown outcome, a later cancellation's delete is re-checked about 2 min later and at the end of `GOOGLE_CALENDAR_VERIFY_MINUTES` (15). A heuristic, not a guarantee | Code; Mocked integration only |
| Monitoring | `/api/v1/health` adds `calendar_sync: off \| ok \| degraded`; a counts-only log line every 5 min; local-only `calendar_sync_status.py` (read-only) and `calendar_sync_retry.py` (dry run by default) that refuse non-local databases | Code; Local tests |
| User-visible status | Owner-only "Google Calendar" row in booking details ("In your calendar", "Updating… (retried automatically)", "Not in your calendar yet"; for a cancelled booking "Removed from your calendar", "Removing from your calendar…", "Not removed: still in your calendar") with **Try again**; a failure shows an amber notice that stays until dismissed (`af7c666`); notes on the booking and cancellation confirmations; markers in My Bookings; polling every 10 s only while something is pending; nothing shown while sync is off | Code; Local tests (CI) |
| Production | Enabled on 2026-12-14: all three `GOOGLE_*` settings and the client Secret File configured in Render, with one dedicated shared calendar. The permanent ownership arrangement for the Google Cloud project, OAuth client and shared calendar remains unresolved and awaits the supervisor's decision (D17). | Production: health `calendar_sync: ok` (observed 2026-12-14); manual end-to-end check (owner-reported) |

### 7.2 Status summary

| Item | Status | Evidence | Remaining work |
|---|---|---|---|
| Backend sync engine (create, delete, leases, retries, F2, F3) | Implemented | Code; Mocked integration; External verification (local rehearsal) | R9 (eight failed attempts, then recovery) was optional and not run |
| Frontend sync experience for the booker | Implemented | Code; Local tests (CI); Production (owner's manual check) | — |
| Admin visibility of sync problems | **Partial** | Admin bookings list carries `calendar_sync`; no admin health view, re-verify, bulk retry or drift audit in the app | Decision required (D9); the bulk retry script has no production path |
| Backfill of bookings made while sync was off | **Decision required** (D8); none implemented or performed | Code: none. 0009 creates no rows; such bookings show no sync state and are never created in Google unless retried | V2_SPEC B.10 #12 recommended a bounded, admin-run initial sync of future bookings only |
| OAuth lifecycle in production | **Operational risk.** Audience External, publishing status **Testing**: the refresh token expires seven days after the production sign-in, and sync then fails until someone reconnects (DEPLOYMENT §11). The permanent ownership arrangement for the Google Cloud project, OAuth client and shared calendar remains unresolved and awaits the supervisor's decision (D17). | Production configuration (owner-reported) | Reconnect before each expiry; permanent arrangement (company ownership, Internal or In production) awaits the supervisor (D7, D17). Personal mode is not being pursued now |
| Time zones | Atrium writes events in `Asia/Kuwait`; the shared calendar's own time zone is `Asia/Riyadh`. Both are UTC+3 with no daylight saving, so times agree; neither setting is to be changed without a decision | Owner-reported | — |
| Real Google verification | **Done.** Local rehearsal 2026-12-13 on a spare account and throwaway calendar: R0–R8 passed (create, duplicate create, cancel, network outage, hand-deleted event with restore off and on, revoked access and reconnect); evidence `atrium-rehearsal-evidence\g15-live-rehearsal-2026-12-13\` (held outside the repository by the owner). Production 2026-12-14: one booking appeared in the calendar and was removed after cancellation | External verification (owner-run rehearsal); Production (manual, owner-reported; not automated) | — |

## 8. Security and engineering decisions (workstream F)

| # | Item | Status | Evidence |
|---|---|---|---|
| S1 | Argon2id (argon2-cffi defaults); passwords 12–1024 characters; rehash on login; uniform timing with a dummy hash; hashing behind a concurrency gate (503 when full) | Implemented | Code; Local tests |
| S2 | Server-side sessions: random 32-byte token, only its SHA-256 stored; HttpOnly, Secure, SameSite=Lax; 12 h default | Implemented | Code; Local tests |
| S3 | Session revocation: logout; database trigger on `is_active` change (0003); password reset by the seed script revokes all | Implemented | Code; Local tests |
| S4 | Login throttling per IP and per account, keys stored as HMAC, successful login refunds; registration limits per IP and per address | Implemented | Code; Local tests |
| S5 | Email verification: HMAC-signed, 30-minute, single-use link in the URL fragment | Implemented | Code; Local tests; Mocked integration |
| S6 | Role protection (`CurrentAdmin`), role read on every request, no request field can set a role | Implemented | Code; Local tests (CI) |
| S7 | Admin changes and their audit row in one transaction; a failed audit undoes the change | Implemented | Local tests (CI) |
| S8 | Origin check on state-changing requests; 64 KiB body limit; security headers (CSP frame-ancestors, nosniff, no-store, HSTS in production); trusted client IP only via `cf-connecting-ip` after verification | Implemented; `CLIENT_IP_HEADER` unset in production until DEPLOYMENT §3 checks pass | Code; Local tests |
| S9 | **Audit append-only is enforced only against the application.** The table owner can TRUNCATE `admin_audit` or drop its trigger. Which database role the production API connects as is not recorded in this repository and requires owner verification; if it is the table owner, this applies to production. The two-role grant table in `docs/REFERENCE.md` (formerly in the README) predates rooms, sync and audit and is stale | Proposed, not approved: separate migration-owner and application roles with minimal grants | Code (0012 docstring); `docs/REFERENCE.md` |
| S10 | Secrets: never in the repository, chat or logs; `.env` contents never read in development sessions; generated secrets in Render; Google client file kept outside the repository | Implemented as practice and start-up checks | Code; process rule |
| S11 | Start-up refuses: insecure `DATABASE_URL`, partial `GOOGLE_*`, registration without its mail settings, `SESSION_COOKIE_SECURE=false` with non-loopback origins | Implemented | Code; Local tests |
| S12 | Operational limits: Neon and production steps are owner-run only; operator scripts refuse non-local databases; the API does not check the schema revision at start-up (health checks are not schema checks) | Recorded constraint | Code; DEPLOYMENT §9 |

Open findings kept for a business decision (DEPLOYMENT §10): no advance-booking limit (a
booking in year 9999 is accepted; the schedule shows dates only up to 2100); bare Unix
timestamps accepted as UTC.

## 9. Infrastructure and CI (workstream G)

### Current state

| Item | Status | Evidence |
|---|---|---|
| Render deploy of `42fc1e7` (PR #3) | **Done** 2026-12-13, manual deploy. Schema unchanged (0012). After the Google settings were added, Render built either `42fc1e7` or `1b92120` (which commit is not recorded; owner to confirm); the application is identical, as `1b92120` changes only the local sign-in helper | Owner-reported |
| Google Calendar in production | Enabled on 2026-12-14: Google Calendar API and OAuth set up in a separate production Cloud project (Desktop client); refresh token created in an isolated local workspace with the fixed helper (PR #5); Secret File and the three `GOOGLE_*` settings in Render; worker starts; `/api/v1/health` 200 `{"status":"ok","database":"ok","calendar_sync":"ok"}` observed 2026-12-14; manual booking-and-cancellation check passed (owner-reported) | Production |
| Registration (current) | temporarily **enabled** (`{"enabled":true}`, observed 2026-12-14) by the owner's decision, pending the supervisor's evaluation; the long-term onboarding policy is still open (D15) | Production |
| Post-deploy checks of `42fc1e7` | **Done** 2026-12-13. Observed by a tool: `/api/v1/health/live` 200 `{"status":"ok"}`; `/api/v1/health` 200 `{"status":"ok","database":"ok","calendar_sync":"off"}`; `/api/v1/auth/registration` 200 `{"enabled":false}`; the served bundle `index-DDl2JsaF.js` matches the local build of `af7c666`. Owner-reported: employee sign-in, Day schedule, My Bookings and sign-out; Admin and the audit trail. No booking created | Production |
| Neon production at revision **0012** | Done 2026-12-12: owner-run reviewed helper, `MIGRATION COMMITTED`, `VERIFICATION: PASS` | Production (owner-reported; DEPLOYMENT §5) |
| Neon branches | `production`; `backup-before-0012` (at 0004, never written); `rehearsal-0012` (0004 → 0012 rehearsed, PASS). `backup-at-migration` was **not** created | DEPLOYMENT §5 |
| First Office Administrator (P0–P5) | **Done** 2026-12-13: the first designated employee account, promoted with the reviewed P0–P5 SQL; the permanent `role.grant` audit row verified | Owner-reported; DEPLOYMENT §12 |
| Brevo delivery for the current release | **Verified in production** 2026-12-13 in a controlled window: registration enabled temporarily, a real registration email delivered through Render and Brevo, the owner's account registered, password set and signed in; registration then disabled again (`{"enabled":false}` observed). Link reuse **not** tested in production (verified locally). Local test key revoked earlier | Owner-reported; External verification (local); DEPLOYMENT §7 |
| Auto-Deploy on the live service | **Off**: owner-verified in the Render dashboard 2026-12-13 (not tool-verified); checked again before every future merge | Owner-reported; DEPLOYMENT §9 step 7 |
| Manual deployment, migration before deploy, Save-only environment edits | Documented | DEPLOYMENT §5, §9 |
| Branch protection / required checks on `deploy/render-neon-brevo` | Not available on the current GitHub plan (API answers 403) | GitHub |
| PostgreSQL versions | CI 16.16 and 18.7; local native 18.7 (`atrium_v2_registration`); `docker-compose.yml` still `postgres:16-alpine` | Code; CI |
| Client IP header checks | Not verified | DEPLOYMENT §3 |
| Browser QA on real devices | Not done (only Chromium screenshots of the UX branch) | — |
| Render Free cold starts | Accepted limitation (section 1); the full fix, separate static hosting, is Deferred (section 11) | Production |
| Alternative hosting: Northflank | Investigated 2026-12-13 (no account created); **not approved** (D16) | Investigation record |

### Release history

| Date (UTC) | Event | Evidence |
|---|---|---|
| 2026-12-12 13:47 | PR #1 (release) merged into `deploy/render-neon-brevo` (merge `3a78688`); deployed to Render 13:55 | GitHub; Production (deploy record only) |
| 2026-12-12 16:28 | PR #2 (permanent CI) merged (`6a13f73`); CI passed on PostgreSQL 16 and 18.7 | Local tests (CI) |
| 2026-12-13 08:28 | Render deploy of `6a13f73` (CI configuration only, same application); how it was started is not recorded (owner to confirm) | Production (deploy record only) |
| 2026-12-13 | Smoke tests (DEPLOYMENT §9 step 11) against `6a13f73`: health and registration GETs 200 (`ok`, `ok`/`ok`/`off`, `{"enabled":false}`); record sheet 12 of 12 PASS (sign-in; Day view today and next day; one booking created, listed, shown with `calendar_sync` `disabled`, cancelled; `/admin` notice with no Admin API request; Admin API 403; sign-out). One cancelled test booking remains, kept in history. Not proven in production: overlap prevention and concurrency (CI only), `calendar_sync` writes and 0011, `admin_audit` | Production (GETs observed by a tool; record-sheet checks observed by a scripted browser after the owner signed in; account identity owner-reported, role observed) |
| 2026-12-13 18:36 | PR #3 (UX Batches 1–2, UX audit fixes F02/F03/F04, docs) merged with a normal merge commit, `42fc1e7` (parents `6a13f73`, `af7c666`). Frontend and docs only: no backend, migration, dependency, `render.yaml` or environment change. Post-merge CI run `49147834964` passed (frontend; backend on PostgreSQL 16 and 18.7) | GitHub; Local tests (CI) |
| 2026-12-13 20:30 | PR #5 merged (`1b92120`): the local Google sign-in helper keeps listening until Google's reply arrives. Helper and its tests only; CI passed twice: the pull-request validation before the merge (run `49158889572`, on the branch commit `dd907e7`) and the post-merge run on `deploy/render-neon-brevo` (run `49160026572`, on `1b92120`); no deploy needed | GitHub; Local tests (CI) |
| 2026-12-14 | Google Calendar switched on in Render (owner); health `calendar_sync: ok`; manual end-to-end check passed | Production (health observed; check owner-reported) |
| 2026-12-14 08:46 | PR #4 merged (`bbe5766`): records the Google Calendar go-live and tidies the project documents. Documentation only (`DEPLOYMENT.md`, `README.md` and files under `docs/`). CI run `49247335092` on the merge passed | git; GitHub Actions |
| 2026-12-14 09:28 | PR #6 merged (`6573ed1`): repository hygiene. Documentation only (`DEPLOYMENT.md`, `README.md`, this roadmap and `docs/V2_SPEC.md`). CI run `49254461913` on the merge passed | git; GitHub Actions |
| 2026-12-14 11:17 | PR #7 merged (`46d429b`): README redesign, technical detail moved to `docs/REFERENCE.md`, screenshots added under `docs/images/`. Documentation only, plus comment lines in `.env.example`. CI run `49273886459` on the merge passed | git; GitHub Actions |

## 10. Implemented improvements and bug fixes

### 10.1 Merged (on `deploy/render-neon-brevo`)

* V1 hardening (2026-11-30 to 12-04): session revocation on credential and activation
  change, login throttling and Argon2 concurrency, database connection released during
  password checks, maximum booking duration, bounded working-day validation, body size
  limit, cross-session data isolation, origin and input validation, configuration checks,
  trusted edge client IP, Brevo reliability, Neon TLS (`verify-full`) and test-database
  safety.
* Room-scoped bookings, per-room advisory lock, removal of the old constraint-name text
  match (V2_SPEC B.9 items 1–3).
* Cycle 7: migration 0012 downgrade constraint names fixed; 0011/0012 file dates
  corrected; apostrophe consistency in the cancel dialog.
* `fb26e15` "harden schedule and booking dialog flows" (independently reviewed, APPROVE
  WITH ACCEPTED LIMITATIONS): a refresh never replaces a time the employee chose; no
  double submit; the dialog cannot be dismissed while saving, and reopens if the browser
  force-closes it; on 409 the time is cleared and Book stays off until a new time is
  chosen; a 90-minute end is not shortened; a date change resets the time; a room
  deactivated mid-session is removed from the Day view with a message. Accepted
  limitations: not tried in a real Chromium; repeated Escape while saving may flicker;
  leaving mid-save loses the confirmation (the booking is saved).
* Stage 3 review regressions (`scheduleRegressions.test.tsx`): scroll position kept
  across re-checks, focus after a dialog whose opener is gone, Week-view booking, opening
  position, Today with reduced motion, overnight bookings, phone agenda.
* UX Step 0 audit fixes (Batches 1–2) and UX audit Phase 1 fixes F02, F03, F04: section
  10.2.

### 10.2 UX Step 0 audit and Batches 1–2: **merged** (PR #3, 2026-12-13)

Developed on `ux/step0-baseline` (the `atrium-ux` worktree, uncommitted, based on
`15c8d3c`) with local Vitest (369 tests at the end of Batch 2), type check, lint, build
and Playwright checks in Chromium against the fake API; reports and diffs in
`atrium-ux-baseline\2026-12-12-*`. Integrated as `88ce418` on a branch from `6a13f73`,
keeping every `fb26e15` safety behaviour, then merged in PR #3 and deployed in `42fc1e7`.

| Audit finding (Step 0) | Severity | Fix | State |
|---|---|---|---|
| I1 Day view breaks with many rooms | High | B2-1: 168px minimum columns; calendar becomes its own scroll area only when rooms overflow; pinned headers and time axis; "N rooms, scroll sideways" note and fades | Merged |
| I2 Empty production day looks unfinished; hint hidden by auto-scroll | High | Batch 1: hint pinned in the toolbar; Classroom's details to be filled by an admin | Merged; Classroom data open (D1) |
| I3 Phone bottom bar wraps "Room Schedule" | Medium | "Schedule" visible label, full accessible name | Merged |
| I4 Admin tabs cut off, no arrow keys | Medium | Full accessible tabs pattern with fades | Merged |
| I5 Utilisation table broken on phones | Medium | B2-2: one card per room below 640px | Merged |
| I6 Touch targets below 44px on phones | Medium | Batch 1 sizes; New booking dialog's pinned button row on phones | Merged |
| I7 Cancelling a started booking says the whole time frees up | Low | "The rest of this booking, until 11:30 / midnight tonight…" | Merged |
| I8 Destructive styling dominates admin list | Low | B2-3: neutral Cancel button; "Confirmed" badge removed | Merged |

**UX audit Phase 1** (2026-12-13; report held outside the repository by the owner, at
`atrium-ux-audit\2026-12-13-phase1\`): F02 (audit-trail clarity) and F03/F04
(calendar-failure feedback) are fixed in `af7c666`, part of `42fc1e7`. F01 (office
cancellations are silent) needs a product decision; F05–F13 and the P3 items are
deferred. None of them is part of this milestone.

Step 0 proposals not implemented: P7 Room Discovery (cancelled, section 4.3); P8 a "Now"
strip with the employee's next booking (not approved); P9 rescheduling (not in V2, B7;
accepted for future design as workstream H, section 11.1).

### 10.3 Superseded records

`docs/RELEASE_HANDOFF_CYCLE5.md`, `docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md`,
`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md` and `docs/FINAL_GIT_REVIEW_CYCLE8B.md` are kept
as historical records. Their release targets, test counts and blocker lists are
superseded by this document and DEPLOYMENT.md.

### 10.4 Contradictions resolved

| # | Conflict | Resolution |
|---|---|---|
| C1 | V2_SPEC numbers `employees.role` as 0009; the repository has 0009 `calendar_sync` and the role in 0012 | The repository chain is authoritative |
| C2 | V2_SPEC B.5 Google design vs the built G1.5 | Built behaviour is section 7.1; B.5 items are not requirements unless re-approved |
| C3 | 0010 did not rename Huddle Room (`…0004`) pending evidence of suitability; the owner later decided Focus Room exists with Huddle Room's capacity and amenities | Focus Room is an approved room (R5), created through Admin, not by renaming or migration. `…0004` exists only on old local databases where the demo seed ran |
| C4 | V2_SPEC A.8 records an owner-reported Brevo registration in production before V2; DEPLOYMENT §7 then said delivery was unverified | That check predates the current release. Production delivery for the current release verified 2026-12-13 (owner-reported; section 9) |
| C5 | DEPLOYMENT.md §9 said PR #1 was open | Fixed in `c10290c` |
| C6 | Cycle 7/8B record 1530 backend and 354 frontend tests | Superseded by the counts in section 5; the one-test difference between CI (1533) and local (1532 + 1 skipped) is the Windows-only skip |
| C7 | README header described "the single HQ meeting room" and "Phase 2" | Fixed in `c10290c` |
| C8 | README "Known limits" said events deleted by hand are not recreated, contradicting its F2 section | Fixed in `c10290c` (section 7.1 is correct) |
| C9 | README database-role grant table (now in `docs/REFERENCE.md`) lists only V1 tables | Stale; part of S9 |
| C10 | V2_SPEC says local Docker moved to PostgreSQL 18; `docker-compose.yml` is `postgres:16-alpine` | Compose is 16; CI covers 16 and 18.7; native local is 18.7. Open (D12) |
| C11 | `scripts/seed_neon.py` says employees have no role column | Stale since 0012; the script is frozen by decision (not to be modified without approval) |
| C12 | "My Bookings: upcoming, past and cancelled" | Implemented as two views, cancelled inside "Past & cancelled"; accepted as meeting the requirement |
| C13 | An earlier working note: leave `atrium-g15` untouched at `15c8d3c` until production verification passes | Superseded: verification passed and `fb26e15` was merged and deployed |
| C14 | Cycle 5 handoff: a refused registration domain gets the neutral answer | Corrected in cycle 6: 422 naming the allowed domains, no email sent |
| C15 | `docs/ux/ROOM_DISCOVERY.md` numbers its decisions D1 to D5, colliding with section 13 | Different things. The record is kept verbatim; section 4.3 calls them F1 to F9; D-numbers here refer only to section 13 |

## 11. Deferred and optional features

None of these is a requirement. Each needs an explicit owner decision before work starts.

| Feature | Source | Classification |
|---|---|---|
| Booking edit / reschedule / room move / Quick Extend | V2_SPEC B.1, B.6, B.7; UX P9 | Future enhancement: accepted for planning and design as workstream H (section 11.1); not approved for implementation (B7, D3) |
| Reactivating a cancelled booking | V2_SPEC B.7 | Deferred |
| Book Now (next free slot) | V2_SPEC B.6 | Deferred (Slice 4 never started) |
| Multi-day `GET /api/v1/calendar` replacing `/availability` | V2_SPEC B.3 | Deferred; current views work on `/availability` |
| Private meetings and the shared privacy policy | V2_SPEC B.6 | Out of scope (cycle 7). If ever approved, the policy must cover every route before any private booking exists |
| Booking inspector drawer | V2_SPEC B.6 | Deferred |
| Extended analytics (cancellation rate, busiest hours, seat utilisation report) | V2_SPEC B.6 | Deferred |
| Admin Google tools: health view, re-verify, drift audit, bulk retry in the app | V2_SPEC B.5 | Decision required (D9). A calendar state mark and filter in Admin → All bookings exist on the unmerged feature branch only (section 12.5); retry, bulk retry, re-verify and drift audit are not built |
| `.ics` download | V2_SPEC B.5 | Deferred |
| Re-syncing event locations after a room rename | V2_SPEC B.10 #13 | Deferred (leave existing events) |
| Live room kiosk | V2_SPEC B.10 #14 | Deferred (recommended) |
| Recurring bookings, QR check-in, no-show release, watchlists, personal iCal feeds, maintenance workflows | V2_SPEC B.7 | Out of scope |
| Room-level opening hours, editing policies in the app, admin email notifications | Cycle 7 | Out of scope |
| Single sign-on | `docs/REFERENCE.md` "Adding single sign-on later" | Optional, not planned |
| Separate static frontend hosting (full cold-start fix) | V2_SPEC B.7 | Deferred |
| "Now" strip with your next booking | UX P8 | Proposed, not approved |
| Per-user appearance: theme presets, accent colour, light, dark and system modes | Owner, 2026-12-31 | Future enhancement: accepted for design and prototyping as workstream I (section 11.2); not approved for implementation (D18) |
| Ranking finder results by historical demand | V2_SPEC B.4 | Deferred |

### 11.1 Future workstream H: Booking Management — Editing & Rescheduling

**Status: Future enhancement.** Accepted by the owner on 2026-12-13 for planning and
design. **Not** part of V2, **not** approved for implementation, **no** delivery date. It
changes none of section 15's criteria and none of phase 2's demonstration steps. No code,
migration or endpoint is written for it until D3 is decided after a design phase; until
then the path stays cancel and rebook (B7). (Workstream letters B and E are unused; H
avoids implying a link to any earlier lettering.)

**Proposed capabilities** (for design; none is committed):

1. Change the date and time of an upcoming booking.
2. Move an upcoming booking to another available room.
3. Edit the title, description and attendee count.
4. Validate every change as a new booking is validated: availability, room active,
   capacity, duration and the applicable policies (B3, B4, B5).
5. Keep the booking's identity and history: the same booking id (and, with sync on, the
   same calendar event id) is updated, rather than each change becoming a cancellation
   plus a new booking.

**Engineering considerations** (for the design):

* **Atomic updates and concurrency.** One transaction per change: the booking row
  `FOR UPDATE`, then the room rows involved `FOR SHARE` in ascending `id` order, so two
  opposite moves cannot deadlock (V2_SPEC B.1), with the per-room locking booking
  creation already uses (section 5.2). The edit must race safely with a cancellation, a
  room deactivation and a capacity change, as creation does.
* **Overlap constraint.** `ex_bookings_room_no_overlap` stays the authority (B2). An
  overlapping change is refused and reported as a 409, leaving the booking unchanged.
* **Conflicts and capacity.** Clear outcomes for: the new time or room taken; the target
  room inactive; attendees above the target capacity; unknown capacity (counts refused,
  B5); a historical booking with a NULL count being moved (the user states the count; the
  server never infers it, V2_SPEC B.1); and a booking already above a since-lowered
  capacity (R10; V2_SPEC B.10 #3, still open).
* **Google Calendar, when sync is on.** G1.5 (section 7.1) writes only present/absent
  state and has no event-update path. An edit needs one: update the existing event (same
  deterministic id) for time, title and location, bump the revision in the booking's own
  transaction, record outcomes only for the same revision, and reuse the existing retry,
  backoff and retry endpoint. V2_SPEC's `(g, upsert)` refers to the unbuilt B.5 outbox
  (C2) and is input only. With sync off, nothing changes.
* **Audit, history and permissions.** Today only administrative changes are audited
  (`admin_audit`); booker changes leave no history. The design must decide where each
  change's before/after is kept (append-only) and who may change what (booker, Office
  Administrator, or both) under the existing role checks (S6) and visibility rules (B8).
* **Confirmation before saving.** Show old and new values and ask for confirmation; no
  double submit; a 409 keeps the user's edits and refreshes availability, as in the
  hardened booking dialog (`fb26e15`).

**Left to the design phase** (part of D3; nothing decided here): the scope and its order
(end time only, time, room, details); employee and administrator permissions, including
whether admins may edit others' bookings and how the booker is told; rules for started or
ended bookings; where change history is stored and who can see it; acceptance criteria and
tests.

### 11.2 Future workstream I: Personalisation & Appearance

**Status: Future enhancement.** Accepted by the owner on 2026-12-31 **for design and
prototyping only** (D18). **Not** part of V2, **not** approved for implementation, **no**
delivery date. It changes none of section 15's criteria. No code, token, setting or
database change has been made for it. Implementation needs a separate owner approval
after the design has been reviewed.

**Idea.** Each person can make Atrium feel like their own workspace. Atrium becomes a
design-led product in which appearance is something the user controls, within limits the
design sets.

**What the design project explores**

1. Curated theme presets and colour palettes.
2. A person choosing their own accent colour or palette.
3. Light, dark and system-following modes.
4. Supported adjustments such as typography or interface density, where they are useful.
5. An immediate preview, and a clear reset to the default appearance.
6. Whether a preference is kept on one device or saved to the account and follows the
   person across devices. This is an open design question, not a decision. The second
   option would need a stored preference, and therefore a migration and an API change,
   each with its own approval. The first keeps a value in the browser; the session
   design's rule that nothing about a signed-in person is kept in browser storage
   (section 5.1, sign-in) must be weighed against it in the design, since an appearance choice is
   not booking data but is still tied to a person.

**Principles the design must keep**

* Personalisation applies to one person. It is never set globally for all employees.
* Clay & Linen (section 4.4) remains the default and the product's identity. Someone who
  chooses nothing sees exactly what exists today.
* The design-token system stays the foundation: a theme is a set of token values, and
  components keep using semantic token names only.
* Colour contrast and accessibility are preserved in every preset and for every colour a
  person may pick. A choice that cannot meet the documented contrast ratios is not offered.
* Success, warning, danger, booking status, focus and disabled states stay understandable
  without relying on colour alone, as they are today (section 4.5).
* Navigation, information hierarchy, keyboard access, screen-reader behaviour and phone
  usability are not changed by any appearance choice.
* No arbitrary CSS and no uncontrolled layout customisation.
* No paid themes, theme marketplace, subscription or external service. Zero additional
  cost, like every other item.

**Not decided:** the presets themselves; whether a free colour choice is offered or only
curated palettes; which adjustments beyond colour and mode are worth offering; where the
preference lives; how a dark mode treats the booking grid and its states; acceptance
criteria and tests. Each belongs to the design phase.

## 12. Current verified status (2026-12-14)

The date in this heading is that of the production record in section 12.2, which has not
been re-checked since. The other subsections carry their own dates: 12.1 was brought up
to date on 2026-12-23, 12.3 is a local checkpoint of 2026-12-12 and 13, and 12.5 is a
development checkpoint of 2026-12-31 that is not production.

### 12.1 Repository

| Item | Value | Evidence |
|---|---|---|
| Deployed branch | `deploy/render-neon-brevo` at `46d429b` when checked on 2026-12-23 (merge of PR #7). The three merges after `1b92120` (PRs #4, #6 and #7) changed documentation only, so the application code is still that of `42fc1e7`, with the local sign-in helper of `1b92120`. Which commit Render runs is covered in section 9, not here | git |
| Protected demo worktree (owner's machine) | `atrium-g15`, `feat/g15-calendar-sync` at `fb26e15`; runs the local supervisor demo; never modified | git |
| Development worktree (owner's machine) | `atrium-g15-next`; `feat/atrium-hardening` (created 2026-12-13 from `6a13f73`, merged in PR #3) was developed here | git |
| Migration head | `0012` | Code |
| Latest CI | Run `49273886459` on `46d429b` (the PR #7 merge, documentation only): success, read from GitHub on 2026-12-23. The latest run on an application change is `49147834964` on `42fc1e7`: success (backend on PostgreSQL 16 and 18.7; frontend). Locally on `af7c666`: frontend 423 tests, tsc, ESLint, build | GitHub Actions; Local tests |
| Google sign-in workspaces (owner's machine) | `atrium-gcal` (rehearsal; its `.env` holds the rehearsal account's settings, whose token expires about 2026-12-20) and `atrium-gcal-prod` (isolated production sign-in at `1b92120`; its `.env` and the local client file are to be deleted once Render is confirmed, DEPLOYMENT §11; owner to confirm) | git |
| Other worktrees (owner's machine) | `atrium-ux` (`ux/step0-baseline` at `15c8d3c`, uncommitted UX work, identical to the snapshot `atrium-ux-baseline\2026-12-12-batch2\full-uncommitted.diff` when checked read-only on 2026-12-13); `atrium-release-fixes` (`42ffdbb`, same tree as `fb26e15`); `atrium-ci-permanent`, `atrium-ci-admin-sql` (CI branches, merged or superseded); `meeting-room-booking` (`feat/v2-multi-room-calendar` at `d30a775`, with uncommitted older Neon tooling) | git worktree list |

### 12.2 Production

| Item | Status |
|---|---|
| Neon `production` | 0012, verified by the owner's helper on 2026-12-12 |
| Render | `42fc1e7` application, deployed manually 2026-12-13 (owner-reported); employee and administrator checks passed (owner-reported); Auto-Deploy off (owner-verified) |
| Health | `{"status":"ok","database":"ok","calendar_sync":"ok"}` (observed 2026-12-14) |
| Registration | temporarily **enabled** (`{"enabled":true}`, observed 2026-12-14) by the owner's decision, pending the supervisor's evaluation; the long-term onboarding policy is still open (D15). Production Brevo delivery and a real registration were verified 2026-12-13 in a controlled window (owner-reported) |
| Google Calendar sync | Enabled on 2026-12-14; OAuth app External, in Testing (seven-day token); dedicated shared calendar; no backfill (D8). Observed 2026-12-14; no later sign-in is recorded here. The permanent ownership arrangement for the Google Cloud project, OAuth client and shared calendar remains unresolved and awaits the supervisor's decision (D17). |
| First Office Administrator | The first designated employee account, provisioned 2026-12-13 with P0–P5; `role.grant` audit row verified (owner-reported) |
| Rooms | Four active: Classroom (capacity unset, unchanged), Meeting Room 10, Workspace 6, Focus Room 4; three `room.create` audit rows verified; no descriptions or amenities (owner-reported) |

### 12.3 Local checkpoint (2026-12-12, updated 2026-12-13)

Reported by the local working session, not independently observed, except where marked
read-only QA. None of it is production evidence.

| Item | Status |
|---|---|
| Database | `atrium_v2_registration`, PostgreSQL 18.7 at `127.0.0.1:5432`, user `atrium_v2_local`, revision 0012 |
| Account | One account, registered through the app (local registration with Gmail SMTP); active; role `admin`, granted by the one-off audited script (section 6.1, D14): exactly one `role.grant` row in the same transaction; sessions, password, email and other details preserved |
| Rooms | Read-only QA 2026-12-13: all four active, as in section 6.3 (three `room.create` rows; one `room.update` removed Meeting Room's whiteboard to match R3, another set Classroom's capacity and amenities) |
| Demo bookings | Read-only QA 2026-12-13: four confirmed bookings in their intended rooms, created through the app by the owner, plus three cancelled duplicates (history kept) |
| Backend suite | Against `atrium_v2_registration_test` (owner `atrium_v2_local`, UTF8; CONNECT and TEMPORARY revoked from PUBLIC): **1532 passed, 1 skipped, 0 failed, 0 errors**; 41 test files. The skip is the Windows symbolic-link permission test (passes in Linux CI). No non-loopback connection attempt; working database snapshot and write counters unchanged. Evidence: Local tests |
| Frontend suite | Not run at this checkpoint (CI only: 401 passed) |
| Brevo end-to-end test | 2026-12-13, on a temporary database `atrium_v2_brevo_test` and a second backend on port 8001: registration, Brevo email, password setup and sign-in passed; the used link was refused. The database was then dropped and the test files removed; `atrium_v2_registration` was never connected to |
| Local servers | Backend and frontend running; used by the owner in a real browser |

### 12.4 Where details live

| Topic | Document |
|---|---|
| Overview, local setup, tests | `README.md` |
| Local development workflow, scripts, local troubleshooting | `docs/DEVELOPMENT.md` |
| System structure and flows | `docs/ARCHITECTURE.md` |
| Database schema and migration history | `docs/DATA_MODEL.md` |
| Endpoint-by-endpoint API reference | `docs/API_REFERENCE.md` |
| API contracts, settings, Google behaviour, self-managed hosting | `docs/REFERENCE.md` |
| Operational diagnosis and escalation | `docs/OPERATIONS_RUNBOOK.md` |
| Deployment, Neon migration rules, Brevo, first admin (P0–P5) | `DEPLOYMENT.md` |
| Original V2 design and rationale | `docs/V2_SPEC.md` |
| Cycle evidence | `docs/*CYCLE*.md` |
| Room Discovery decisions (cancelled) | `docs/ux/ROOM_DISCOVERY.md` |
| Proposed future direction (proposal, not approved) | `docs/FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md` (section 18) |
| Development checkpoint of the unmerged feature branch | Section 12.5 |
| UX audit reports | `atrium-ux-baseline\` and `atrium-ux-audit\` (held outside the repository by the owner) |
| Production migration helper and review | `atrium-neon-preflight\production-0012\` (held outside the repository by the owner) |

### 12.5 Development checkpoint (2026-12-31): feature branch, **not production**

Everything in this section is **local development evidence** about a branch that is
pushed but **not merged and not deployed**. It changes no status in sections 5 to 7 and
nothing in section 12.2: production still runs the application of `42fc1e7`, and the
deployed branch is still at `46d429b`.

| Item | Value |
|---|---|
| Branch | `feat/atrium-ux-foundations`, based on `21d009e` (the documentation branch of PR #8 at that time) |
| Latest commit | `43a7e51`, pushed to GitHub on 2026-12-31 |
| Pull request | None opened. Not merged into `deploy/render-neon-brevo`; not deployed |
| Migration head | Still `0012`. The branch adds no migration |

**What the branch contains**

| Item | Commit | What it does |
|---|---|---|
| U4, request timeouts | `aa089cc` | Separate messages for a timed-out read and a timed-out change; a timed-out read is retried once, a change never |
| U6, form error focus | `85b85f2` | After a failed submit, focus moves to the first invalid field or to the error message |
| U3, no "Loading…" on returning to the window | `db06755`, reverted by `c8959f7` | **Reverted and deliberately deferred.** The attempt kept a marker in browser storage, which an older open tab would not write, so a newer tab could go on showing the previous employee's page until the identity check answered. Any future solution must keep identities apart across tabs, including tabs running an older bundle, and must never show cached private information while the identity is uncertain |
| U7, administrator cancellation feedback | `c16b16b` | Cancelling on an employee's behalf reports the calendar outcome the server returned, instead of assuming the event was removed |
| U11, administrator dialogs while saving | `c16b16b` | The cancel, room and activation dialogs cannot be closed or resubmitted while a save is in flight |
| FS-7 stage A, calendar state in Admin | `8435c55` | Admin → All bookings marks a booking whose calendar event is still updating or has failed (not in the calendar, or not removed), and `GET /admin/bookings` accepts `calendar_sync=pending\|failed`, applied before paging |
| FS-7 stage C1, health accuracy | `49745c1` | A failed sync counts against health only while its booking has not ended |
| FS-7 stage C2, refused credentials | `43a7e51` | When Google refuses the stored credentials, the booking's row stays pending, no retry attempt is used, it is tried again after the longest delay, and health reports `degraded` until a sync succeeds |

U and FS numbers are those of `docs/FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md`.

**Validation (Local tests; a developer machine and a throwaway local PostgreSQL 18)**

| Check | Result |
|---|---|
| Backend, final full run on `43a7e51` | 1,602 passed, 1 skipped, 0 failed, 0 errors |
| Backend, an earlier full run on the same code | 1 error. That run took far longer than usual and its output was not kept, so the failing test was neither identified nor diagnosed before the successful re-run. Recorded as an unexplained one-off, not as resolved |
| Backend, focused calendar tests for C2 | 181 passed |
| Frontend | 480 passed across 23 files, run at stage A. The frontend tree did not change afterwards |
| Ruff check and format | Clean on the final code |
| `git diff --check` | Clean |
| TypeScript build and ESLint | Passed at the stage A frontend validation; not re-run after the backend-only C2 change |
| GitHub Actions | **No run exists for the feature branch**: CI runs only for the deployed branch and pull requests into it. The earlier documentation run of PR #8 passed |
| Real browser, phone and screen reader | **Not tested.** Frontend evidence is jsdom only |

**FS-7: what remains**

* **Stage B, administrator retry: not implemented.** No retry endpoint, no migration
  `0013`, no new audit action and no bulk retry. The audit table's constraints allow only
  the existing actions, so an audited retry needs a migration, and with it a decided
  migration path. It still needs D9.
* **Stage D, worker efficiency: not implemented.** The worker's polling is unchanged.
* The proposed shortening of the wait a request spends on its own Google attempt is
  **not implemented**.

**Known limits of C2.** It does not solve every Google sign-in problem; the seven-day
token (D7, D17) is unchanged.

* The "credentials refused" signal is kept in the process's memory.
* After a restart it is unknown until a later attempt meets the refusal, which for rows
  already waiting can take about 30 minutes.
* More than one process would each hold its own signal. The deployment runs one.
* A sync that succeeds with a still-cached access token does not prove that the refresh
  token is healthy.
* A refusal met only during the background check that an event is still present does not
  set the signal.
* A `401` from the Calendar API itself, after a fresh token, remains an ordinary failure
  that uses attempts.
* During a long outage rows stay pending, including for bookings that have since ended.

## 13. Outstanding decisions

| # | Decision | Recommendation on record | Needed before |
|---|---|---|---|
| D1 | Classroom's real capacity, description and amenities | Local: capacity 20 and amenities set through Admin (2026-12-13), description intentionally empty. Production: left unchanged on 2026-12-13 (capacity unset); do not invent; an admin enters real values | Attendee counts on Classroom bookings (B5) |
| D2 | Provision Meeting Room, Workspace and Focus Room in **production** (through Admin, as R6), and when | **Decided and done 2026-12-13:** created through Admin with capacities 10, 6 and 4; no descriptions or amenities | — |
| D3 | Approve booking editing / rescheduling (workstream H, section 11.1) for implementation, after its design phase sets the scope, permissions and acceptance criteria. **Already decided 2026-12-13:** a future enhancement for planning and design; not in V2; no delivery date | Design phase first, using the V2_SPEC B.1 room-move rules as input | Any implementation work on workstream H |
| D4 | Employee management in the app: which of list, deactivate/reactivate, role grant/revoke, password reset | None on record | Any employee-admin work |
| D5 | Company booking policies: office hours, working days, maximum length, advance limit | Set `MAX_ADVANCE_DAYS` once confirmed (DEPLOYMENT §10) | Production policy enforcement |
| D6 | Password reset procedure (self-service email, admin-initiated, or owner-run script) | A reviewed owner-run procedure first (DEPLOYMENT §12) | Accounts that lose their password |
| D7 | Google OAuth app type: Internal Workspace app, or External "In production" | Avoid "Testing" (7-day tokens). **Interim, 2026-12-14:** sync runs with an External app in Testing; access is renewed about every seven days (operational risk, section 7.2). Personal mode is not being pursued now | A permanent arrangement (D17) |
| D8 | Backfill: create events for future confirmed bookings made while sync was off | Bounded, admin-run, future bookings only (V2_SPEC B.10 #12). Sync went live 2026-12-14 without one; none implemented or performed | Relying on the calendar for bookings made before 2026-12-14 |
| D9 | Admin-facing sync tools (health detail, bulk retry, re-verify) and a production path for the operator scripts | None approved. **2026-12-31:** the foundations exist on the unmerged feature branch (section 12.5): a calendar state mark and filter for administrators, and more truthful health. An audited administrator retry, bulk retry and re-verify are **not built** and still need this decision, together with a migration for the new audit action | Operating sync in production; any administrator retry |
| D10 | Separate database roles to protect the audit trail (S9) | Proposed | Claiming the audit trail is tamper-resistant |
| D11 | Find a Room Phase 2 (backend finder) | **Moot:** Find a Room cancelled 2026-12-13 (section 4.3) | — |
| D12 | Move `docker-compose.yml` to PostgreSQL 18 | V2_SPEC B.10 #9 decided 18 for local and CI | Local parity work |
| D13 | Room display order other than alphabetical | Keep alphabetical (R8) | — |
| D14 | `scripts/admin_role.py` refuses port 5432, where the native local database runs: support that case through a reviewed change, or keep one-off audited scripts as the local method | None on record | The next local role change |
| D15 | Enable registration in production (`REGISTRATION_ENABLED=true`), or leave it off by a recorded decision (section 15.2 #4) | **Decided 2026-12-13:** production delivery verified in a controlled window, then **off by default** until the owner decides the employee onboarding policy. **2026-12-14:** observed enabled; left on temporarily by the owner's decision until the supervisor has evaluated Atrium. The onboarding policy itself remains open | Opening registration to employees |
| D16 | Move hosting from Render Free to Northflank | Investigated 2026-12-13: Sandbox plan always on, needs a payment card, and the provider says it is not for production; not approved | Any hosting change |
| D17 | Permanent ownership of the Google Cloud project, OAuth client and shared calendar: company account, and Internal or In production publishing | Awaits the supervisor's evaluation | Ending the seven-day reconnection |
| D18 | User-controlled appearance personalisation (workstream I, section 11.2): approve it for implementation after its design has been reviewed. **Already decided 2026-12-31:** accepted for design and prototyping only; implementation is not approved; no delivery date; Clay & Linen stays the default; per person, never global | Design and prototype first, on the existing design tokens, with the accessibility principles of section 11.2 | Any implementation work on workstream I |

## 14. Ordered completion roadmap

No dates are set. Phases are ordered by dependency; a phase starts only after its
prerequisites. Owner-only steps are marked **(owner)**.

### Phase 0: Records (**done**)

1. Add this document. Done in `c10290c`.
2. Correct stale records (C5, C7, C8). Done in `c10290c`.
3. Update the working note about `atrium-g15`. Superseded (C13).

Acceptance: no document states a status that this one contradicts; every change shown as a
full diff and approved before it is applied.

### Phase 1: Production go-live checks (owner) (**done** except the optional step 6)

Independent of phase 2.

1. Auto-Deploy off (DEPLOYMENT §9 step 7). Done 2026-12-13, owner-verified.
2. Smoke tests (§9 step 11). Done 2026-12-13: all passed; one cancelled test booking
   stays in history.
3. First Office Administrator (§12, P0–P5), Admin views and the audit row. Done
   2026-12-13, for the first designated employee account; audit row verified.
4. D1 and D2: rooms through Admin and Classroom's real details. D2 done 2026-12-13; D1
   open (Classroom unchanged).
5. Brevo verification (§7), then a controlled registration test. Done 2026-12-13:
   delivery, registration, password and sign-in; registration disabled again. Production
   link reuse not tested.
6. Optional: client IP header checks (§3).

Acceptance: each step's result recorded (outcomes only, no personal data or secrets);
sections 9 and 12.2 updated.

### Phase 2: Local supervisor demonstration

Runs only on the local database `atrium_v2_registration`; never touches production. A
local demonstration is **not** production readiness, and nothing done locally counts as
Production evidence.

Done: local administrator promoted with an audit row; local backend suite run (section
12.3); Meeting Room, Workspace and Focus Room created through Admin with the values in
R3–R5; all four rooms verified read-only through `GET /api/v1/rooms` and the database;
sample bookings added through the app across several rooms and days, including a
cancellation (all 2026-12-13 except the first two).

Remaining, in order:

4. Review desktop and phone screenshots of the Schedule (Day and Week), New booking,
   My Bookings, Admin and the sign-in screens.
5. Run the final employee and administrator smoke tests: sign in, book, conflict (409),
   cancel; admin views, cancel with a reason, room edit, audit trail.

Acceptance: each step recorded with its outcome; four rooms returned by the API; no step
marked done without its evidence.

### Phase 3: UX integration (**done** 2026-12-13)

UX Batches 1–2 were integrated as `88ce418` on a branch from `6a13f73`, keeping `fb26e15`'s safety
behaviour, merged in PR #3 with CI green and deployed in `42fc1e7` (section 10.2).
Acceptance was: I1–I8 resolved on the merged branch; CI green; no regression in the
`fb26e15` dialog behaviour; the owner's visual sign-off.

### Phase 4: Find a Room, Phase 1 (frontend) (**cancelled** 2026-12-13)

Cancelled by the owner with Find a Room (section 4.3); not part of V2 and not a release
blocker. It would have implemented F1–F7 with tests, then an owner evaluation and
decision D11 (now moot).

### Phase 5: Google Calendar go-live (**initial milestone done** 2026-12-14)

1. Rehearsal on a spare account and throwaway calendar (GC1). Done 2026-12-13: R0–R8
   passed (section 7.2).
2. Production project, Desktop client, shared calendar, token and Render settings. Done
   2026-12-14 (owner); health `ok`; manual booking-and-cancellation check passed.
3. Remaining: renew access about every seven days while the app is in Testing; decide the
   permanent arrangement (D7, D17) and backfill (D8); admin sync tools stay D9.

Acceptance was: rehearsal results recorded as External verification; health `ok`;
documented recovery for a revoked or expired token (DEPLOYMENT §11).

### Phase 6: Administration and security hardening

Depends on: decisions D4, D5, D6, D10.

1. Employee management to the decided scope.
2. Password reset procedure.
3. Database role separation and updated grant table (S9).
4. Confirmed booking policies in Render.

Acceptance per decided item; every admin change audited in the same transaction; no
public route can create an admin.

### Phase 7: Deferred features

Only on explicit approval of an item from section 11, each with its own design, decision
record and phase. Workstream H (section 11.1) may run its design phase when the owner
chooses; its implementation enters this phase only after D3. It has no delivery date and
does not affect phases 0–6 or section 15. Workstream I (section 11.2) is the same: its
design and prototyping may run when the owner chooses, its implementation only after D18,
with no delivery date.

## 15. Final acceptance criteria

Each criterion must hold with the evidence named. Local supervisor-demo readiness is
phase 2's acceptance and implies neither 15.1 nor 15.2.

### 15.1 Approved V2 scope complete

Status 2026-12-14: **not met.** V2 is not complete.

1. Employees can sign in, view Day and Week schedules, book, view details, see upcoming
   and past/cancelled bookings and cancel, on phone, tablet and desktop (Local tests in
   CI, and owner browser check).
2. Admins can manage rooms, see and filter all bookings, cancel with a reason, view
   utilisation, policies and the audit trail (Local tests in CI; owner browser check).
3. Every item in section 13 is decided or explicitly carried forward.
4. This document matches the repository and production.

### 15.2 Production go-live ready

Status 2026-12-14: **met** for the deployed milestone. This does not complete V2:
section 15.1 and the open decisions in section 13 remain.

1. Production runs the merged code at revision 0012 or later, with smoke tests recorded
   (Production). **Met:** `42fc1e7`, checks in section 9.
2. At least one Office Administrator exists in production, provisioned with its audit
   row (Production). **Met:** 2026-12-13, the first designated employee account.
3. Production has the four approved rooms with real capacities and amenities, or a
   recorded decision explains any exception (Production; D1, D2). **Met with a recorded
   exception:** four rooms; Classroom's capacity unset and no amenities entered, by the
   owner's decision (D1 open).
4. Registration is either enabled after Brevo verification (External verification) or
   deliberately left off by a recorded decision. **Met on 2026-12-13:** verified, then off
   by decision (D15). Since 2026-12-14 registration is on again, temporarily, by the
   owner's decision pending the supervisor's evaluation; the onboarding policy is open.
5. Google Calendar is either verified on a real calendar (External verification) or
   deliberately left off by a recorded decision. **Met:** verified in a local rehearsal
   (2026-12-13) and on in production with a manual end-to-end check (2026-12-14), subject
   to the seven-day token risk (D7, D17).
6. CI passes on PostgreSQL 16 and 18.7 and the frontend checks, on the deployed code.
   **Met:** run `49147834964` on `42fc1e7`.

## 16. Development and safety rules

These rules apply to everyone who changes the repository or operates Atrium. They come
from the owner's standing instructions and the project's history.

**Process**

1. Read this document first, then verify any status it gives against the code before
   relying on it.
2. Prepare each proposed change separately and show its **complete diff** for review;
   apply it only after explicit approval, one logical group at a time; check the applied
   file matches the reviewed version; then run Ruff (backend) and review `git diff`.
3. Stage, commit, push, merge or open a pull request only when the owner asks for it.
   Commits are authored as the owner. Work on a branch, never directly on
   `deploy/render-neon-brevo`.
4. Do not invent features, capacities, policies or data. Unknown stays unknown.
5. Report evidence with the labels at the top of this document; never describe mocked as
   real, local as production, or zero CI checks as passing.

**Databases and migrations**

6. Only the owner connects to Neon, with the reviewed helper and the URL entered at a
   hidden prompt. Never run `alembic` against Neon. Production migration work outside the
   reviewed helper is rehearsal-only.
7. Never modify migrations 0001–0012. Schema changes are new revisions, reviewed in full,
   with up/down tests, bearing in mind that the next Neon migration applies them to
   production.
8. Tests run only against a database whose name ends in `_test`, verified (host, port,
   database, user) before running; `TEST_DATABASE_URL` is set in the process environment
   only.
9. Never reset, drop, truncate or recreate a working database; snapshot row counts before
   and after any local write.
10. Rooms are created through Admin with an audit row, not by migrations (R6).

**Secrets and services**

11. Do not read or modify `.env` files during development work; never print credentials,
    tokens, password hashes, session tokens or database URLs; never use `PGPASSWORD`.
12. Do not contact Render, Neon, Brevo or Google unless the task explicitly authorises
    it; read-only GitHub queries are acceptable for status.
13. Real email and real Google Calendar actions need the owner's explicit go-ahead.

**Shell and environment**

14. Shell commands that delete, copy or start containers use `set -euo pipefail`,
    validate exact paths before any `rm`, verify each copied file, never copy a `.env`,
    and use disposable, loopback-only containers.
15. Do not touch other worktrees or checkouts of this repository unless the task names
    them. Never use a bare `git stash`; the stash is shared between worktrees.
16. Do not add dependencies without showing that existing ones cannot do the job.
17. Preserve the `fb26e15` booking-dialog safety behaviour and its tests in any UI work.
18. Never copy a `.env` between worktrees or checkouts. On the owner's machine, never
    modify the protected demo worktree or its running demo (section 12.1), and never use
    the demo database (section 12.3) for development tests. A fresh clone has neither.

## 17. Historical project context and reconciliation

**HAAC Projects 0.1, 0.2 and 0.3** are the owner's earlier ChatGPT project conversations
about Atrium, held outside the repository. Their decisions enter this document only as the
owner restates them; a decision is not treated as missing merely because it is not in Git.
Disagreements between them, this document and the code are recorded here, not resolved by
assumption.

| # | Decision or fact | Source | Roadmap reference | Implementation evidence | Result |
|---|---|---|---|---|---|
| HC1 | Google Calendar rehearsals use a separate, spare Google account; the primary account is never used for testing; account and calendar confirmed before any real Google action | Historical project context; restated by the owner 2026-12-13 | GC1 (4.6), 7.2, phase 5 | `docs/REFERENCE.md` "Live testing uses a dedicated test account and calendar only"; the 2026-12-13 rehearsal used a spare account | Agrees |
| HC2 | Find a Room: design approved, implementation pending (later **cancelled** by the owner, 2026-12-13) | Owner, 2026-12-13 | 4.3 (F1–F9), phase 4, D11 | No `/find` page or finder endpoint at `6a13f73` | Agrees |
| HC3 | Booking editing and rescheduling: future enhancement for planning and design only; D3 is the implementation gate | Owner, 2026-12-13 | B7, 11.1, D3 | No edit endpoint or UI | Agrees |
| HC4 | Employee management needs an owner decision | Owner, 2026-12-13 | 6.2, D4 | No employee-management endpoints | Agrees |
| HC5 | Other deferred features keep their original classifications | Owner, 2026-12-13 | 11 | None built | Agrees |
| HC6 | G1.5 exists; real account connection and external event verification outstanding; sync off; not to be rebuilt | Owner, 2026-12-13 | 7.1, 7.2 | Code; production health reported `calendar_sync: off` (2026-12-13) | Agreed then; since rehearsed and switched on (2026-12-14, section 7.2) |
| HC7 | Production administrator and production rooms pending; Render Free cold starts accepted | Owner, 2026-12-13 | 9, 6.3, D1, D2; section 1 | Production: health only at the time | Agreed; administrator and rooms since provisioned 2026-12-13 (section 12.2) |
| HC8 | Northflank investigated, not approved | Owner, 2026-12-13 | 9, D16 | No configuration for it in the repository | Was absent; added in the reconciliation |
| HC9 | Brevo verified locally; production key, IP ranges and settings deployed; production delivery untested; registration off | Owner, 2026-12-13 | 5.1, 9, 12.2, D15 | Production `GET /auth/registration`: `{"enabled":false}` (2026-12-13) | Section 9 said "Not verified"; updated in the reconciliation. Production delivery since verified 2026-12-13 (section 9) |
| HC10 | Local completion: four rooms, administrator and audit, four demo bookings, backend 1532 passed + 1 skipped, CI 1533 backend and 401 frontend | Owner, 2026-12-13 | 5, 6.3, 12.3 | Read-only QA 2026-12-13; CI run `48997730610` | Agrees |

**Not yet available** (gaps, not decisions): the contents of HAAC Projects 0.1 to 0.3
beyond HC1, which product stage each corresponds to, and any decision agreed there that
the owner has not yet restated. Each is added only when the owner supplies it.

## 18. Proposed future direction (proposal, 2026-12-31; **not approved**)

[FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md](FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md) is an
evidence-based assessment of the product, its interface and its architecture, written on
2026-12-31 from the code at `46d429b` and public sources. It is a **proposal awaiting
approval**. It decides nothing, changes no status in this document and schedules no
work. Its proposals are numbered FS-1 to FS-13 so that they cannot be confused with the
decisions in section 13. Nothing in production was checked for it. FS-13 was added later
the same day for workstream I (section 11.2), and the document gained a progress note
for the feature branch of section 12.5.

Its direction in one sentence: before Atrium gains any capability, make it run without
its developer.

| Group | Proposals | Decisions in section 13 they wait on |
|---|---|---|
| Immediate, no application code | **First: FS-3**, owner verification of two production settings (the registration email-domain list and the client-address setting used by sign-in throttling). Both are **unverified**; if wrong, registration could be open to anyone or sign-in could be blocked for everyone. Then FS-1 a permanent Google sign-in, which is a choice of user type and publishing status and is not the same as Google verifying the app. It assesses Personal mode as a fourth route: viable only if the account that owns the shared calendar creates a new project, replacing the current client and token, and only after a rehearsal; D7 records Personal mode as not being pursued, so taking it up needs a new decision. And FS-2 an independent encrypted dump and one rehearsed restore; **it recommends no snapshot on the database host**, because whether one is charged on the free plan is not confirmed | D15; D7, D17; a backup procedure and where a copy may be kept (new, not yet numbered) |
| Immediate, engineering | FS-4 free repository checks (Dependabot, code and secret scanning, Ruff and an image build in CI); FS-5 a batch of small UX corrections | Owner approval only |
| Next development phase | FS-6 account lifecycle (password reset and change, administrator deactivate and reactivate); FS-7 calendar sync an administrator can see and recover; FS-8 changing a booking, narrow first scope (workstream H); FS-9 booking rules confirmed and shown in the form; FS-10 a repeatable migration path after 0012; FS-11 a few real-browser checks | D4, D6; D9; D3; D5 |
| Longer term, only on evidence from use | FS-12 recurring bookings | A new decision: currently Out of scope (section 11) |
| Longer term, design first | FS-13 personalised appearance (workstream I): design and prototyping only | D18 |

It recommends **against** reviving Find a Room (section 4.3 stands), check-in and
no-show release, reminders, two-way calendar sync, further dashboards, approval
workflows and quotas, keep-alive pinging, and any paid service. Zero additional cost
is a requirement of every proposal. Six of them (FS-1, FS-2, FS-4, FS-6, FS-8 and FS-11)
are free only on a condition that is not yet confirmed, such as secure
organisation-controlled storage already existing or the repository staying public; the
proposal document lists each condition and what happens if it fails.

Adopting any proposal needs the owner's decision, recorded in sections 13 and 14 in the
usual way. The proposal document itself changes nothing in sections 11, 13 and 14, and
they remain the authority. Those sections were updated on 2026-12-31 only for what the
owner decided or what changed in fact: workstream I (sections 11 and 11.2, and one
sentence in phase 7 of section 14), D18, and the note on D9's row that records the
feature-branch work of section 12.5. No other proposal has been adopted.
