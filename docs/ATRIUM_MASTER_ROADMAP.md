# Atrium master product roadmap

**Status of this document:** the authoritative reference for Atrium's product scope,
decisions, current state and remaining work. Established 2026-12-12; reconciled on
2026-12-13 with the owner's status updates and the historical project context
(section 17); updated 2026-12-13 for the production release of `42fc1e7` and the initial
production setup (sections 9, 12.2 and 15.2). It supersedes the working summaries of earlier cycles; it does not
replace the detailed records it cites, which stay the place for procedures and
evidence (section 12.4).

**How to keep it true:** update it in the same change as any work that alters a status,
a decision or a verified fact. Never raise a status without the evidence the label
requires. When a record and the code disagree, the code and its tests win for what
exists, and this document records the disagreement (section 10.4).

---

## Status and evidence labels

Every feature row carries one status and the strongest evidence that exists for it.

| Status | Meaning |
|---|---|
| **Implemented** | Built end to end for its stated scope (backend, frontend where relevant, tests) |
| **Partial** | Some of the stated scope exists; the rest is listed under remaining work |
| **Pending** | Approved or required, not built |
| **Out of scope** | Explicitly deferred or excluded by a recorded decision; not to be built without a new decision |
| **Future enhancement** | Not part of the current V2 deliverables. Accepted by the owner as a future product enhancement for planning and design only; **not approved for implementation** and given no delivery date. Implementation needs a later decision after its design phase |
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
earlier project conversations (HAAC Projects 0.1 to 0.3), supplied by the owner and not
held in Git (section 17).

---

## 1. Product vision

Atrium is an internal meeting-room booking platform for one office (time zone
`Asia/Kuwait`). Employees see every room's schedule, find a free room that fits their
meeting, book it in a few steps and manage their own bookings. An Office Administrator
runs the rooms, keeps an eye on usage and can step in on any booking, with every
administrative change recorded in an audit trail. Bookings can optionally appear on a
shared Google Calendar.

Principles that have held through every cycle:

* **The database is the authority.** Double booking is prevented by a PostgreSQL
  constraint, not by the interface. The interface is a convenience; the server decides.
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
employee web interface. V1 was hardened over many review cycles (session revocation,
login throttling, body limits, origin checks, test-database safety) and deployed to
Render + Neon on 2026-12-02 to 2026-12-04 (commit `2e2b867`, revision 0004).

### 2.2 V2: multi-room operations platform

`docs/V2_SPEC.md` (draft, 2026-12-04 to 2026-12-06) defined V2. It is the source of the
original product goals below. It is **not** an accurate description of what was built:
its migration numbering and its Google Calendar design were superseded (section 10.4).
Its Part B slices were:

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

The complete required scope is the union of: the V2 slices that remain approved, the
Office Administrator scope of cycle 7 (`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md`), the
approved Room Discovery decisions of 2026-12-12, and the room and provisioning decisions
of 2026-12-12. Section 5 lists each item with its status.

## 3. Approved architecture

| Layer | Choice | Evidence |
|---|---|---|
| Frontend | React 19, TypeScript, Vite 6, TanStack Query 5, React Router 7, Tailwind 4; self-hosted DM Sans | Code (`frontend/package.json`) |
| Backend | FastAPI, async SQLAlchemy with asyncpg, Pydantic settings, Python 3.13 in the image | Code |
| Database | PostgreSQL 16 or newer; production Neon 18.7; `btree_gist` for the room-scoped exclusion constraint | Code; Production (0012 migrated) |
| Migrations | Alembic, linear chain 0001 to 0012, run **by hand**; never by Render; one transaction per upgrade | Code; Production |
| Hosting | One Render Free Docker web service serving both the built frontend and the API from one origin (`https://meeting-room-booking-zzjb.onrender.com`) | Production (deploy record) |
| Email | Brevo HTTPS API in production (`MAIL_PROVIDER=brevo`); SMTP supported for local use | Code; Mocked integration |
| Calendar | Optional Google Calendar sync to one shared calendar, design G1.5 | Code; Mocked integration |
| CI | GitHub Actions `.github/workflows/ci.yml` on `deploy/render-neon-brevo`: backend on PostgreSQL 16 and 18.7, frontend tests, type check, lint, build | Local tests (CI) |

Time handling: one office time zone; all day boundaries and booking windows are
computed on the server; times are stored in UTC and returned with the office offset.

## 4. Approved product and UX decisions

Decisions are listed with their date and source. Anything not listed here or in section
13 is not decided.

### 4.1 Rooms

| # | Decision | Date, source |
|---|---|---|
| R1 | Final room names: **Classroom, Meeting Room, Workspace, Focus Room** | 2026-12-09 (0010 names), 2026-12-12 (Focus Room) |
| R2 | The HQ room (fixed id `00000000-0000-4000-8000-000000000001`) is **Classroom**. **Local database:** capacity **20**, set by an administrator through Admin (audited `room.update`, 2026-12-13); its description is intentionally left empty. **Production:** capacity **not established**; it stays NULL ("Capacity not listed") until an administrator sets a real value there. No number is invented | V2_SPEC B.10 #1; migration 0010; local read-only QA 2026-12-13 |
| R3 | **Meeting Room**: capacity 10; display, speakerphone, video conferencing, wheelchair access. "Large meeting table for leadership reviews and client meetings." | `scripts/seed_demo_rooms.py`; owner choice 2026-12-12 |
| R4 | **Workspace**: capacity 6; display, video conferencing, whiteboard. "Flexible room for team workshops and brainstorming." | same |
| R5 | **Focus Room** reuses the former **Huddle Room**'s capacity (**4**) and amenities (**display, whiteboard**). "Small quiet room for focused individual work and private calls." | Owner choice 2026-12-12 |
| R6 | Rooms are created **through the Office Administrator interface** (`POST /api/v1/admin/rooms`), which writes an audit row, **not** by a new room-seeding migration. Reason: a migration would also insert rooms into production at the next Neon migration, without an audit row, cutting across how rooms are managed | Owner choice 2026-12-12 |
| R7 | Amenities are a fixed whitelist of five codes: `display`, `video_conferencing`, `whiteboard`, `speakerphone`, `wheelchair_access`. Changing it needs a migration | V2_SPEC B.10 #2; `app/rooms.py` |
| R8 | Rooms are ordered by name, ignoring case (Classroom, Focus Room, Meeting Room, Workspace). No custom order unless decided | README "Rooms" |
| R9 | Deactivating a room never cancels or moves its bookings; the HQ room cannot be deactivated | Cycle 7 |
| R10 | Lowering a room's capacity applies to new bookings only; existing bookings are never edited. (V2_SPEC B.10 #3 recommended also warning about future bookings above the new capacity; that warning was not built) | Code `app/admin.py:134` |

### 4.2 Bookings

| # | Decision | Source |
|---|---|---|
| B1 | A booking covers `[start, end)`; back-to-back bookings are allowed | README |
| B2 | Overlap is prevented per room by the exclusion constraint `ex_bookings_room_no_overlap`; one employee **may** hold overlapping bookings in different rooms | V2_SPEC B.10 #5 |
| B3 | Always enforced: no start in the past; start and end on `SLOT_MINUTES` (30) boundaries; technical maximum `MAX_BOOKING_DURATION_HOURS` (8) | README |
| B4 | Company policies (office hours, working days, maximum length, advance limit) are **unconfirmed**; while unset they are not enforced. They stay environment variables, shown to admins read-only | README "Booking policies awaiting confirmation" |
| B5 | `attendee_count` is optional, 1 to the room's capacity; refused while the capacity is unknown. Historical bookings keep NULL; nothing is backfilled | V2_SPEC B.1 |
| B6 | Cancellation sets `status = cancelled`; rows are never deleted; an ended booking cannot be cancelled | README |
| B7 | **Editing or rescheduling a booking is not part of the current V2 deliverables.** Moving a booking to another room and editing its title, attendee count or privacy were deferred (V2_SPEC B.1, B.7). Quick Extend (end time only) was planned for Slice 4 and never built. In V2 the path stays cancel and rebook. **Accepted 2026-12-13 as a future product enhancement for planning and design** (workstream H, section 11.1); **not approved for implementation and no delivery date** (D3). The recorded rules for a future room move (one endpoint, lock order, capacity check, calendar revision) are in V2_SPEC B.1 "Changing a booking" and are inputs to that design | V2_SPEC B.1, B.7; UX audit P9; owner decision 2026-12-13 |
| B8 | Other employees see a booking's title, time and booker's name; never the booker's email or the description | README "Availability" |

### 4.3 Find a Room (Room Discovery), approved 2026-12-12; **cancelled 2026-12-13**

**Cancelled by the owner on 2026-12-13:** production has only four rooms, so a finder adds
little over the Day view. It is not part of V2 and not a release blocker. The decisions
below are kept as a record only; reviving them needs a new owner decision.

Recorded in `docs/ux/ROOM_DISCOVERY.md` on branch `ux/step0-baseline`
(`C:\Users\HP\atrium-ux`, **uncommitted**), with the full proposal in
`C:\Users\HP\atrium-ux-baseline\2026-12-12-room-discovery\PROPOSAL.md`. The decision
record takes precedence over the proposal. A byte-identical copy (SHA-256
`17a4eaf1accf8297db3c1c257dbb5eed45eefd385f1d6073338ad7dabc49f8f0`) is in
`docs/ux/ROOM_DISCOVERY.md` on `feat/atrium-hardening` (recovered 2026-12-13, not yet
committed). The record numbers its own decisions D1 to D5; F1 to F9 below are this
document's names for them (C15).

| # | Decision |
|---|---|
| F1 | A separate page at `/find`, within the Room Schedule area (not a fourth navigation item). Reached from a "Find a room" button, the empty-day and "no time left" notices, and after a 409 conflict. The search lives in the URL |
| F2 | Criteria: date, start time plus **duration** (30 min to 4 h), number of people, required amenities (all must be present). Results update as criteria change |
| F3 | Groups: Available; Available, check the fit; Busy at this time (with nearby times); Doesn't fit (collapsed). Rank: smallest sufficient capacity, then name (V2_SPEC B.4) |
| F4 | Rooms with unknown capacity appear **only** under "check the fit", never as a confirmed match or as too small. A missing amenity is "Not listed", not proof of absence |
| F5 | When nothing fits: up to 3 nearby times within ±2 h, up to 3 rooms missing an amenity, and buttons that loosen the search. Rooms that are too small are never suggested |
| F6 | Booking opens the existing booking dialog pre-filled; after booking the user stays on Find with a confirmation and "View in schedule" |
| F7 | Phase 1 is frontend-only: existing `GET /rooms` and per-room `GET /availability`, sharing the Day view's cache (only a new date fetches); booking through the existing endpoint, which stays the guarantee |
| F8 | Phase 2 (backend `GET /api/v1/rooms/find` and an employee-readable policies endpoint) starts **only after Phase 1 is implemented, tested and evaluated** |
| F9 | Out of scope for Find: multi-day search, rescheduling, recurring bookings |

### 4.4 Visual identity: Clay & Linen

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
* Room information popover: non-modal, capacity, description, amenities, "Book" and
  "Show week"; Escape closes it.
* Keyboard: free slots are one Tab stop; arrow keys move within and across rooms; Enter
  opens the booking form with focus in Title; Escape returns focus to the slot.
* Dialogs: native `<dialog>`, focus returned to the opener; the booking dialog cannot be
  dismissed while saving.
* Visible 2px focus ring; reduced motion respected; status shown by words and icons,
  never by colour alone; 44px touch targets on phones (UX Batch 1, not yet merged:
  section 10.2).

### 4.6 Google Calendar testing

| # | Decision | Source |
|---|---|---|
| GC1 | Real Google Calendar rehearsals use a **separate, spare Google account**. The owner's **primary Google account is never used for testing**. The exact account and the rehearsal calendar are confirmed by the owner before any real Google action (phase 5, step 1) | Owner decision, historical project context (section 17); restated by the owner 2026-12-13. Consistent with README "Live testing uses a dedicated test account and calendar only" |

## 5. Complete feature inventory

Commit for all "Code" evidence: `fb26e15` (the code on `deploy/render-neon-brevo`,
whose head `6a13f73` adds only the CI workflow). "Local tests (CI)" refers to GitHub
Actions run `48997730610` on `6a13f73`: backend 1533 tests in 41 modules passed on
PostgreSQL 16 and 18.7, none skipped; frontend 401 tests in 17 files, type check, lint
and build passed. Separately, the backend suite was run locally on 2026-12-12 against
`atrium_v2_registration_test` (PostgreSQL 18.7): 1532 passed, 1 skipped (a Windows
symbolic-link permission test that passes in Linux CI), 0 failed, 0 errors. The frontend
suite has not been run locally at this checkpoint; frontend evidence is CI only.

### 5.1 Employee experience (workstream A)

| Feature | Status | Evidence | Acceptance criteria | Remaining work | Depends on |
|---|---|---|---|---|---|
| Sign in / sign out | Implemented | Code; Local tests (CI); Production: sign-in and sign-out smoke tests passed 2026-12-13 (DEPLOYMENT §9 step 11) | Generic error for wrong email or password; session cookie HttpOnly, Secure, SameSite=Lax; nothing in browser storage | — | — |
| Self-registration with email verification | Implemented, **off in production** | Code; Local tests (CI); Mocked integration (Brevo, SMTP); owner-reported local end-to-end registration through Gmail SMTP on `atrium_v2_registration`; **External verification, local (2026-12-13):** real Brevo API delivery, then registration, password setup and sign-in on an isolated test database, and the used link refused on reuse (owner-reported browser results; database state checked read-only) | No account until the emailed link is used; same answer for new and existing addresses; domain allowlist enforced; completion does not sign in; never creates an admin | **Production, 2026-12-13 (owner-reported):** with registration enabled temporarily for a controlled test, a real Brevo email was delivered through Render, and the owner's real account was registered, its password set and signed in; registration was then disabled again (`{"enabled":false}`). Single-use replay of the link was **not** separately verified in production (verified locally only). Registration stays off by default until the onboarding policy is decided (D15) | D15 |
| Password reset | **Decision required** | Code: none ("Ask your administrator"); no admin tool exists either | — | Decide a procedure (section 13, D6) | — |
| Room Schedule, Day view | Implemented | Code; Local tests (CI) | All active rooms; free and booked slots; own bookings marked "Yours"; current-time marker; closed and past days handled | Scaling to many rooms is in UX Batch 2 (unmerged) | — |
| Room Schedule, Week view | Implemented | Code; Local tests (CI) | One room, Sunday to Saturday; previous/next week; booking from any day | None for scope; phones use Day view by design | — |
| Find a Room (date, time, capacity, amenities) | **Cancelled** 2026-12-13 (section 4.3) | None in code: no finder page and no finder endpoint | — | None: not part of V2 | — |
| Room information (capacity, amenities, description) | Implemented | Code; Local tests (CI) | Popover and room picker show capacity ("Capacity not listed" when unknown) and amenity labels | Real room data provisioned locally; production pending (section 6.3) | — |
| Booking creation and validation | Implemented | Code; Local tests (CI); hardened in `fb26e15` | Title 1–200, description ≤ 2000, attendees ≤ capacity; only free, future, on-grid times offered; 409 clears the time and refreshes; no double submit; cannot be dismissed while saving | Real-browser check of the forced-close case (accepted limitation) | — |
| Booking details | Implemented | Code; Local tests (CI) | Date, time, duration, room, booker, status, cancellation by office with reason; attendees, description and calendar state only for the owner | — | — |
| My Bookings: upcoming, past, cancelled | Implemented | Code; Local tests (CI) | Two views: "Upcoming" and "Past & cancelled" (cancelled bookings are in the second, each with its status); grouped by date; empty state | Information-hierarchy polish is optional UX work | — |
| Cancellation by the booker | Implemented | Code; Local tests (CI) | Separate confirmation; ended bookings cannot be cancelled; slot frees at once | Wording for a started booking is in UX Batch 1 (unmerged) | — |
| Editing / rescheduling | **Future enhancement**: not in V2 (B7); accepted for planning and design, not approved for implementation | Code: no edit endpoint or UI | To be set in the design phase (section 11.1) | Design phase for workstream H (section 11.1); implementation only after D3 | D3 |
| Responsive desktop, tablet, phone | Implemented, polish partly unmerged | Code; Local tests (CI); Playwright screenshots of the UX branch at 375/768/1280/1440 px (Chromium only) | No horizontal page scroll; phone agenda and room picker; 44px phone targets | Merge UX Batches 1–2; real devices, Safari, Firefox and a screen reader are untested | UX integration (phase 3) |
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
  admin. Roles change only outside the app, through one of two supported methods, each
  writing the role change and its audit row in one statement or transaction:
  `scripts/admin_role.py` for the local databases it accepts, and the owner-run SQL in
  DEPLOYMENT.md §12 for production.
* On 2026-12-12 the native local database (port 5432, refused by the tool) was promoted
  once by a scratchpad script following the same audited pattern. This is a historical
  exception, not a supported method; see D14.

### 6.2 Admin features

| Feature | Status | Evidence | Acceptance criteria | Remaining work |
|---|---|---|---|---|
| All Bookings, with search and filters (dates, room, employee, status, text), paged | Implemented | Code; Local tests (CI) | Descriptions never listed; literal `%` and `_` in search | Admin booking detail / inspector drawer not built (V2_SPEC B.6): Out of scope unless decided |
| Administrative cancellation with a reason | Implemented | Code; Local tests (CI) | Reason 3–300 characters; booker sees "Cancelled by the office" and the reason; 409 if cancelled or ended | No email to the booker (not required by any record) |
| Room creation and editing | Implemented | Code; Local tests (CI) | Unique name ignoring case; capacity 1–500 and cannot be removed; amenities from the whitelist; audited | — |
| Room activation / deactivation | Implemented | Code; Local tests (CI) | Optional reason; warns that bookings are kept; HQ room cannot be deactivated | — |
| Room utilisation | Implemented (narrower than V2_SPEC B.6) | Code; Local tests (CI) | Per room over office hours and working days, ≤ 92 days: bookings, booked and open minutes, share, average attendees | V2_SPEC's cancellation rate and busiest hours were not built (Out of scope unless decided). Utilisation applies today's office hours to the past |
| Audit trail | Implemented | Code; Local tests (CI) | One row per change in the same transaction; no-op edits write nothing; trigger refuses UPDATE and DELETE; operator changes shown as "Owner (operator tool)" | Database-role hardening (section 8, S9) |
| Read-only booking policies | Implemented | Code; Local tests (CI) | `GET /admin/policies` shows the rules in force | Policies themselves unconfirmed (B4) |
| Admin screens (tabs: bookings, rooms, utilisation, audit) | Implemented | Code; Local tests (CI) | Tab only for admins; `/admin` shows employees a notice and sends no admin request; sign-out clears admin caches | Phone layout fixes in UX Batches 1–2 (unmerged) |
| Role grant / revoke | Implemented **outside the app only** | Code; Local tests (CI) including the documented SQL run verbatim | Exact email; active account; audited; repeat is a no-op | In-app role management: Decision required (D4) |
| Employee management (list employees, deactivate, reactivate, create, reset password) | **Decision required** | Code: none. Deactivation is a direct SQL update (the 0003 trigger then ends sessions). No document defines employee-management screens: cycle 5 listed rooms, bookings, cancellation and utilisation as the admin scope, and V2_SPEC B.1 allowed admin grants only by an owner-run script | — | Decide scope (D4); until then, owner SQL procedures only |

### 6.3 Room provisioning status

| Environment | Rooms present | Status |
|---|---|---|
| Local `atrium_v2_registration` (read-only QA, 2026-12-13) | All four, active: Classroom (capacity 20; description intentionally empty), Meeting Room (10), Workspace (6), Focus Room (4) | **Provisioned locally** through Admin → Rooms: three `room.create` and two `room.update` audit rows; Meeting Room, Workspace and Focus Room match R3–R5. Local only; not production evidence |
| Production Neon (2026-12-13) | All four, active: Classroom (existing; capacity unset, left unchanged), Meeting Room (10), Workspace (6), Focus Room (4); no descriptions or amenities added | **Provisioned** through Admin → Rooms by the first Office Administrator: three `room.create` audit rows verified; all four rooms shown in the production Day schedule (owner-reported). Classroom's real details remain D1 |

The three rooms must not be recorded as provisioned in any environment until a read-only
check of that environment shows them.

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
| F2, events deleted by hand | Every minute up to 5 upcoming synced events not checked within `GOOGLE_CALENDAR_CHECK_MINUTES` (60). Deleted: restored under the same id **only** with `GOOGLE_CALENDAR_RESTORE_DELETED=true` (default false), otherwise `failed` and health `degraded` | Code; Mocked integration only |
| F3, uncertain create (0011) | After a create with an unknown outcome, a later cancellation's delete is re-checked about 2 min later and at the end of `GOOGLE_CALENDAR_VERIFY_MINUTES` (15). A heuristic, not a guarantee | Code; Mocked integration only |
| Monitoring | `/api/v1/health` adds `calendar_sync: off \| ok \| degraded`; a counts-only log line every 5 min; local-only `calendar_sync_status.py` (read-only) and `calendar_sync_retry.py` (dry run by default) that refuse non-local databases | Code; Local tests |
| User-visible status | Owner-only "Google Calendar" row in booking details ("In your calendar", "Updating… (retried automatically)", "Not in your calendar yet"; for a cancelled booking "Removed from your calendar", "Removing from your calendar…", "Not removed: still in your calendar") with **Try again**; a failure is shown as an amber notice that stays until dismissed (`af7c666`); notes on the booking and cancellation confirmations; markers in My Bookings; polling every 10 s only while something is pending; nothing shown while sync is off | Code; Local tests (CI) |
| Production | **Off** (all three `GOOGLE_*` unset) | Production configuration per DEPLOYMENT §9 step 10 and §11; not observed by a tool |

### 7.2 Status summary

| Item | Status | Evidence | Remaining work |
|---|---|---|---|
| Backend sync engine (create, delete, leases, retries, F2, F3) | Implemented | Code; Mocked integration | Real-Google rehearsal (roadmap phase 5) |
| Frontend sync experience for the booker | Implemented | Code; Local tests (CI) | Real-browser check once sync runs |
| Admin visibility of sync problems | **Partial** | Admin bookings list carries `calendar_sync`; no admin health view, re-verify, bulk retry or drift audit in the app | Decision required (D9) on admin sync tools; the bulk retry script has no production path |
| Backfill of bookings made while sync was off | **Decision required** (D8) | Code: none. 0009 creates no rows; such bookings show no sync state and are never created in Google unless retried | V2_SPEC B.10 #12 recommended a bounded, admin-run initial sync of future bookings only |
| OAuth lifecycle in production | Pending | — | Decide the OAuth app type (Internal Workspace app, or External "In production"; "Testing" tokens expire after 7 days) (D7); store secrets in Render |
| Real Google verification | **Pending, never done** | — | On the spare Google account (GC1), never the primary account: throwaway calendar: create, cancel, retry, hand-deleted event with restore off and on, then the real calendar |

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
| S9 | **Audit append-only is enforced only against the application.** The table owner can TRUNCATE `admin_audit` or drop its trigger. Production very probably runs the API as the Neon owner role. README's two-role grant table predates rooms, sync and audit and is stale | Proposed, not approved: separate migration-owner and application roles with minimal grants | Code (0012 docstring); README |
| S10 | Secrets: never in the repository, chat or logs; `.env` never read by assistants; generated secrets in Render; Google client file must be outside the repository | Implemented as practice and start-up checks | Code; process rule |
| S11 | Start-up refuses: insecure `DATABASE_URL`, partial `GOOGLE_*`, registration without its mail settings, `SESSION_COOKIE_SECURE=false` with non-loopback origins | Implemented | Code; Local tests |
| S12 | Operational limits: Neon and production steps are owner-run only; operator scripts refuse non-local databases; the API does not check the schema revision at start-up (health checks are not schema checks) | Recorded constraint | Code; DEPLOYMENT §9 |

Open findings kept for a business decision (DEPLOYMENT §10): no advance-booking limit
(a booking in year 9999 is accepted; the schedule shows dates only up to 2100); bare Unix
timestamps accepted as UTC.

## 9. Infrastructure and CI (workstream G)

| Item | Status | Evidence |
|---|---|---|
| Neon production at revision **0012** | Done 2026-12-12 | Production: owner-run reviewed helper, `MIGRATION COMMITTED`, `VERIFICATION: PASS` (owner-reported; DEPLOYMENT §5) |
| Neon branches: `production`; `backup-before-0012` (at 0004, never written); `rehearsal-0012` (0004 → 0012 rehearsed, PASS). `backup-at-migration` was **not** created | Recorded | DEPLOYMENT §5 |
| PR #1 (release) merged into `deploy/render-neon-brevo` | Done 2026-12-12 13:47 UTC (merge `3a78688`) | GitHub |
| Render deploy of `3a78688` | GitHub deployment record: success, 2026-12-12 13:55 UTC | Production (deploy record only) |
| Render deploy of `6a13f73` (PR #2 merge; CI configuration only, same application) | GitHub deployment record: success, 2026-12-13 08:28 UTC; production ran it until `42fc1e7` (below); how it was started not recorded (owner to confirm) | Production (deploy record only) |
| Post-deploy smoke tests (DEPLOYMENT §9 step 11) | **Done** 2026-12-13 against `6a13f73`. Health and registration GETs: 200 `ok`, `ok`/`ok`/`off`, `{"enabled":false}`. Record sheet, 12 of 12 PASS: sign-in; Day view today and next day (Classroom only, "Capacity not listed"); one booking created (201), listed, details (`calendar_sync` `disabled`), cancelled; `/admin` notice with no Admin API request; Admin API 403 "Office Administrators only"; sign-out. Leaves one cancelled "Smoke test" booking (Classroom, 2026-12-14 08:00–08:30). Not proven: overlap prevention and concurrency (CI only), `calendar_sync` writes and 0011, `admin_audit` | Production (GETs observed by a tool; record-sheet checks run and observed by a scripted browser after the owner signed in; account identity owner-reported, role observed) |
| PR #2, permanent CI, merged | Done 2026-12-12 16:28 UTC (`6a13f73`); runs passed on PostgreSQL 16 and 18.7 | Local tests (CI) |
| PR #3 (UX Batches 1–2, UX audit fixes F02/F03/F04, docs), merged | Done 2026-12-13 18:36 UTC with a normal merge commit, `42fc1e7` (parents `6a13f73`, `af7c666`). Frontend and docs only: no backend, migration, dependency, `render.yaml` or environment change. Post-merge CI run `49147834964`: frontend, backend PostgreSQL 16 and 18.7 passed | GitHub; Local tests (CI) |
| Render deploy of `42fc1e7` | **Done** 2026-12-13, manual deploy (owner-reported); **this is what production runs**. Schema unchanged (0012) | Owner-reported |
| Post-deploy checks of `42fc1e7` | **Done** 2026-12-13. Observed by a tool: `/api/v1/health/live` 200 `{"status":"ok"}`; `/api/v1/health` 200 `{"status":"ok","database":"ok","calendar_sync":"off"}`; `/api/v1/auth/registration` 200 `{"enabled":false}`; the served bundle `index-DDl2JsaF.js` matches the local build of `af7c666`. Owner-reported: employee sign-in, Day schedule, My Bookings and sign-out; Admin and the audit trail. No booking created | Production |
| Branch protection / required checks on `deploy/render-neon-brevo` | Not available on the current GitHub plan (API answers 403) | GitHub |
| PostgreSQL versions | CI 16.16 and 18.7; local native 18.7 (`atrium_v2_registration`); `docker-compose.yml` still `postgres:16-alpine` | Code; CI |
| Manual deployment procedure, migration-before-deploy, Save-only environment edits | Documented | DEPLOYMENT §5, §9 |
| Auto-Deploy off on the live service | **Off**: owner-verified in the Render dashboard, 2026-12-13 (not tool-verified); checked again before every future merge | Owner-reported; DEPLOYMENT §9 step 7 |
| First Office Administrator in production (P0–P5) | **Done** 2026-12-13: Faheem Hashim, promoted with the reviewed P0–P5 SQL; the permanent `role.grant` audit row verified | Owner-reported; DEPLOYMENT §12 |
| Brevo delivery for the current release | **Verified in production** 2026-12-13 (owner-reported): registration enabled temporarily for a controlled test, a real registration email delivered through Render and Brevo, the owner's account registered, password set and signed in; registration then disabled again (`{"enabled":false}` observed). Single-use replay **not** separately verified in production (verified locally). Local test key revoked earlier | Owner-reported; External verification (local); DEPLOYMENT §7 |
| Client IP header checks | Not verified | DEPLOYMENT §3 |
| Browser QA on real devices | Not done (only Chromium screenshots of the UX branch) | — |
| Render Free cold starts | Accepted limitation (section 1); the full fix, separate static hosting, is Deferred (section 11) | Production |
| Alternative hosting: Northflank | Investigated 2026-12-13 (no account created); **not approved** for migration (D16) | Investigation record |

## 10. Implemented improvements and bug fixes

### 10.1 Merged (on `deploy/render-neon-brevo`)

* V1 hardening (2026-11-30 to 12-04): session revocation on credential and activation
  change, login throttling and Argon2 concurrency, released database connection during
  password checks, maximum booking duration, bounded working-day validation, body size
  limit, cross-session data isolation, origin and input validation, security-sensitive
  configuration checks, trusted edge client IP, Brevo reliability, Neon TLS
  (`verify-full`) and test-database safety.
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
* Stage 3 review regressions (in `scheduleRegressions.test.tsx`): scroll position kept
  across re-checks, focus after a dialog whose opener is gone, Week-view booking, opening
  position, Today with reduced motion, overnight bookings, phone agenda.

### 10.2 UX Step 0 audit and Batches 1–2: **merged** (PR #3, 2026-12-13)

Integrated onto `feat/atrium-hardening` as `88ce418` (on a branch from `6a13f73`, keeping every
`fb26e15` safety behaviour), merged in PR #3 and deployed in `42fc1e7`. The record below is
historical: the "State" column read "Unmerged" until then. A later UX audit (Phase 1,
2026-12-13; report outside Git at `C:\Users\HP\atrium-ux-audit\2026-12-13-phase1\`) led to
`af7c666` (F02 audit-trail clarity, F03/F04 calendar-failure feedback), also in `42fc1e7`. Its
F01 (office cancellations are silent) is a product decision and F05–F13 and the P3 items are
deferred; none is part of this milestone.

Originally on `ux/step0-baseline` in `C:\Users\HP\atrium-ux`, **uncommitted**, based on `15c8d3c`
(before `fb26e15`). Evidence: local Vitest (369 tests at the end of Batch 2), type check,
lint and build; Playwright screenshots and checks in Chromium, against the fake API.
Reports and diffs: `C:\Users\HP\atrium-ux-baseline\2026-12-12-*`.

| Audit finding (Step 0) | Severity | Fix | State |
|---|---|---|---|
| I1 Day view breaks with many rooms | High | B2-1: 168px minimum columns; calendar becomes its own scroll area only when rooms overflow; pinned headers and time axis; "N rooms, scroll sideways" note and fades | Unmerged |
| I2 Empty production day looks unfinished; hint hidden by auto-scroll | High | Batch 1: hint pinned in the toolbar; Classroom's details to be filled by an admin | Unmerged; data part pending |
| I3 Phone bottom bar wraps "Room Schedule" | Medium | "Schedule" visible label, full accessible name | Unmerged |
| I4 Admin tabs cut off, no arrow keys | Medium | Full accessible tabs pattern with fades | Unmerged |
| I5 Utilisation table broken on phones | Medium | B2-2: one card per room below 640px | Unmerged |
| I6 Touch targets below 44px on phones | Medium | Batch 1 sizes; New booking dialog's pinned button row on phones | Unmerged |
| I7 Cancelling a started booking says the whole time frees up | Low | "The rest of this booking, until 11:30 / midnight tonight…" | Unmerged |
| I8 Destructive styling dominates admin list | Low | B2-3: neutral Cancel button; "Confirmed" badge removed | Unmerged |

Integration risk (resolved in `88ce418`): these changes predated `fb26e15` and touch some of the same files
(`NewBookingDialog.tsx`, `SchedulePage.tsx`). They must be rebased onto the current
`deploy/render-neon-brevo`, keeping every `fb26e15` safety behaviour, and pass CI before
merging.

Proposals from the audit not yet implemented: P7 Room Discovery (now section 4.3), P8 a
"Now" strip with the employee's next booking (not approved), P9 rescheduling (not in
V2, B7; accepted for future design as workstream H, section 11.1).

### 10.3 Superseded records

`docs/RELEASE_HANDOFF_CYCLE5.md`, `docs/FINAL_RELEASE_CODE_REVIEW_CYCLE6.md`,
`docs/FULL_PRODUCT_COMPLETION_CYCLE7.md` and `docs/FINAL_GIT_REVIEW_CYCLE8B.md` are kept
as historical records. Their release targets, test counts and blocker lists are
superseded by this document and DEPLOYMENT.md.

### 10.4 Contradictions resolved

| # | Conflict | Resolution |
|---|---|---|
| C1 | V2_SPEC numbers `employees.role` as 0009; the repository has 0009 `calendar_sync` and the role in 0012 | The repository chain is authoritative; V2_SPEC numbering is historical |
| C2 | V2_SPEC B.5 Google design (outbox, generations, Fernet token in the database, admin health, drift audit, `.ics`) vs the built G1.5 | Built behaviour is section 7.1; V2_SPEC B.5 items are not requirements unless re-approved |
| C3 | Huddle Room → Focus Room: 0010 deliberately did not rename `…0004` pending evidence of physical suitability; the owner later decided Focus Room exists with Huddle Room's capacity and amenities | Focus Room is an approved room (R5), created through Admin, not by renaming or migration. `…0004` exists only on old local databases where the demo seed ran |
| C4 | V2_SPEC A.8 records an owner-reported successful Brevo registration in production (before V2); DEPLOYMENT §7 says Brevo delivery is unverified | That check was of the old deployment and did not cover the current §7 checks (organisation inbox, link rewriting). Status: not verified for the current release |
| C5 | DEPLOYMENT.md §9 says PR #1 is open and not merged | GitHub: merged 2026-12-12 13:47 UTC and deployed 13:55 UTC. DEPLOYMENT.md needs a status update (phase 0) |
| C6 | Test counts: cycle 7/8B record 1530 backend and 354 frontend | Current: CI 1533 backend (PG 16 and 18.7, 0 skipped) and 401 frontend; local backend 1532 passed + 1 skipped (Windows symlink test). The one-test difference is that skip, not a missing test |
| C7 | README header still describes "the single HQ meeting room" and "Phase 2" | Stale; fix in phase 0 |
| C8 | README "Known limits" says events deleted by hand are not recreated; README's F2 section says they can be restored or marked failed | F2 section is correct (section 7.1); fix the "Known limits" line |
| C9 | README database-role grant table lists only V1 tables | Stale; part of S9 |
| C10 | V2_SPEC says local Docker moved to PostgreSQL 18; `docker-compose.yml` here is `postgres:16-alpine` | The checked-in compose file is 16; CI covers 16 and 18.7; native local is 18.7. Whether compose should move to 18 is open (D12) |
| C11 | `scripts/seed_neon.py` says employees have no role column | Stale since 0012; the script is frozen by decision (not to be modified without approval) |
| C12 | "My Bookings: upcoming, past and cancelled" | Implemented as two views, cancelled inside "Past & cancelled"; accepted as meeting the requirement |
| C13 | Memory note "leave `atrium-g15` untouched at `15c8d3c` until production verify passes" | Superseded: verify passed and `fb26e15` was merged and deployed |
| C14 | Cycle 5 handoff: refused registration domain gets the neutral answer | Corrected in cycle 6: 422 naming the allowed domains, no email sent |
| C15 | `docs/ux/ROOM_DISCOVERY.md` numbers its decisions D1 to D5, which collide with section 13's D1 to D5 | Different things. The record is kept verbatim; section 4.3 calls its decisions F1 to F9, and section 13's D-numbers refer only to section 13 |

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
| Admin Google tools: health view, re-verify, drift audit, bulk retry in the app | V2_SPEC B.5 | Decision required (D9) |
| `.ics` download | V2_SPEC B.5 | Deferred |
| Re-syncing event locations after a room rename | V2_SPEC B.10 #13 | Deferred (leave existing events) |
| Live room kiosk | V2_SPEC B.10 #14 | Deferred (recommended) |
| Recurring bookings, QR check-in, no-show release, watchlists, personal iCal feeds, maintenance workflows | V2_SPEC B.7 | Out of scope |
| Room-level opening hours, editing policies in the app, admin email notifications | Cycle 7 | Out of scope |
| Single sign-on | README "Adding single sign-on later" | Optional, not planned |
| Separate static frontend hosting (full cold-start fix) | V2_SPEC B.7 | Deferred |
| "Now" strip with your next booking | UX P8 | Proposed, not approved |
| Ranking finder results by historical demand | V2_SPEC B.4 | Deferred |

### 11.1 Future workstream H: Booking Management — Editing & Rescheduling

**Status: Future enhancement.** Accepted by the owner on 2026-12-13 for planning and
design. It is **not** part of the current V2 deliverables, **not** approved for
implementation, and has **no** delivery date. It changes none of section 15's acceptance
criteria and none of Phase 2's supervisor-demo steps. No code, migration or endpoint is
to be written for it until D3 is decided after a design phase. Until then the path stays
cancel and rebook (B7).

(Workstream letters B and E are not used in this document; H is used to avoid implying a
link to any earlier lettering.)

**Proposed capabilities** (for design; none is committed):

1. Change the date and time of an upcoming booking.
2. Move an upcoming booking to another available room.
3. Edit the title, description and attendee count.
4. Validate every change as a new booking is validated today: room availability, room
   active status, capacity, booking duration and the applicable policies (B3, B4, B5).
5. Preserve the booking's identity and history: the same booking id (and, with sync on,
   the same calendar event id) is updated, rather than every change becoming a
   cancellation plus a new booking.

**Engineering considerations** (to be resolved in the design; recorded so they are not
lost):

* **Atomic updates and concurrency.** Each change is one transaction: the booking row
  `FOR UPDATE`, then the room rows involved `FOR SHARE` in ascending `id` order, so two
  opposite moves cannot deadlock (V2_SPEC B.1), together with the per-room locking that
  booking creation already uses (section 5.2). The edit must race safely with a
  concurrent cancellation, a room deactivation and a capacity change, as creation does.
* **PostgreSQL overlap constraint.** `ex_bookings_room_no_overlap` stays the authority
  for conflicts (B2, principle "the database is the authority"). A changed time or room
  that overlaps another confirmed booking is refused by the constraint and reported as a
  409, leaving the booking exactly as it was.
* **Conflicts and capacity changes.** Clear outcomes for: the new time or room being
  taken; the target room inactive; the attendee count above the target room's capacity;
  a room whose capacity is unknown (counts refused, B5); a historical booking with a
  NULL count being moved (the user states the count, the server never infers it,
  V2_SPEC B.1); and a booking already above a since-lowered capacity (R10; V2_SPEC B.10
  #3, still open).
* **Google Calendar, when sync is enabled.** Built G1.5 (section 7.1) writes only
  present/absent desired state; it has no event-update path. An edit would need one:
  updating the existing event (same deterministic id) for time, title and room
  location, with the revision bumped in the booking's own transaction, outcomes recorded
  only for the same revision, and the existing retry, backoff and retry endpoint
  applying. V2_SPEC's `(g, upsert)` refers to the unbuilt B.5 outbox (C2) and is input
  only. With sync off, nothing changes.
* **Audit, history and permissions.** Today only administrative changes are audited
  (`admin_audit`, section 6.2); booker changes leave no history. The design must decide
  where the before/after of each change is kept, keeping it append-only (principle
  "history is kept"), and who may change what: the booker, an Office Administrator, or
  both, under the existing role checks (S6) and visibility rules (B8).
* **Confirmation before saving.** The interface shows what will change (old and new
  values) and asks for confirmation before saving; no double submit; a 409 keeps the
  user's edits and refreshes availability, matching the hardened booking dialog
  (`fb26e15`).

**Left to the future design phase** (part of D3; nothing is decided here):

* The precise scope and its order, e.g. end time only (Quick Extend), time, room,
  details.
* Employee and Office Administrator permissions, including whether admins may edit
  other people's bookings and how the booker is told.
* Rules for bookings that have started or ended.
* Where change history is stored and who can see it.
* The acceptance criteria and the tests that prove them.

## 12. Current verified status (2026-12-13)

### 12.1 Repository

| Item | Value | Evidence |
|---|---|---|
| Deployed branch | `deploy/render-neon-brevo` at `42fc1e7` (merge of PR #3) | GitHub API |
| Protected demo worktree | `C:\Users\HP\atrium-g15`, `feat/g15-calendar-sync` at `fb26e15`; runs the local supervisor demo; never modified | git |
| Development worktree | `C:\Users\HP\atrium-g15-next`, `feat/atrium-hardening` from `6a13f73` (created 2026-12-13), merged in PR #3. All new work happens here | git |
| Migration head | `0012` | Code |
| Latest CI | run `49147834964` on `42fc1e7`: success (backend on PostgreSQL 16 and 18.7; frontend). Locally on `af7c666`: frontend 423 tests, tsc, ESLint, build | GitHub Actions; Local tests |
| Other worktrees | `atrium-ux` (`ux/step0-baseline` at `15c8d3c`, uncommitted UX work; checked read-only 2026-12-13: identical to the snapshot `atrium-ux-baseline\2026-12-12-batch2\full-uncommitted.diff`, 16 modified files and 2 new test files); `atrium-release-fixes` (`42ffdbb`, same tree as `fb26e15`); `atrium-ci-permanent`, `atrium-ci-admin-sql` (CI branches, merged / superseded); `meeting-room-booking` (`feat/v2-multi-room-calendar` at `d30a775`, with uncommitted older Neon tooling) | git worktree list |

### 12.2 Production

| Item | Status |
|---|---|
| Neon `production` | 0012, verified by the owner's helper on 2026-12-12 |
| Render | `42fc1e7` deployed manually 2026-12-13 (owner-reported); health, database and registration checks observed; employee and administrator checks passed (owner-reported); Auto-Deploy off (owner-verified) |
| Registration | Off (`REGISTRATION_ENABLED=false`; observed 2026-12-13), by decision until the onboarding policy is set (D15). Production Brevo delivery and a real registration verified 2026-12-13 in a controlled window (owner-reported) |
| Google Calendar sync | Off; no production Google credentials configured. Go-live is a separate future decision (phase 5) |
| First Office Administrator | Faheem Hashim, provisioned 2026-12-13 with P0–P5; `role.grant` audit row verified (owner-reported) |
| Rooms | Four active: Classroom (capacity unset, unchanged), Meeting Room 10, Workspace 6, Focus Room 4; three `room.create` audit rows verified; no descriptions or amenities (owner-reported) |

### 12.3 Local checkpoint (latest local session report, 2026-12-12)

These are results reported by the local working session; this document's author did not
observe them directly.

| Item | Status |
|---|---|
| Database | `atrium_v2_registration`, PostgreSQL 18.7 at `127.0.0.1:5432`, user `atrium_v2_local`, revision 0012 (unchanged) |
| Account | One account, registered through the app (registration enabled locally with Gmail SMTP); active; **role `admin`** |
| Local admin promotion | **PASS.** Exactly one `role.grant` audit row, written in the same transaction as the role change; sessions, password, email and other account details preserved. `scripts/admin_role.py` refuses port 5432 by design, so a one-off scratchpad script followed the same audited transaction pattern; the repository tool did not perform it |
| Rooms | Updated by read-only QA, 2026-12-13: all four rooms configured in the **local** database and active: Classroom 20 (description intentionally empty), Meeting Room 10, Workspace 6, Focus Room 4 |
| Meeting Room, Workspace, Focus Room | **Created locally** through Admin → Rooms on 2026-12-13 (three `room.create` audit rows; a `room.update` removed Meeting Room's whiteboard to match R3, and another set Classroom's capacity and amenities). Production provisioning done 2026-12-13 (section 6.3, D2) |
| Test database | `atrium_v2_registration_test`, owner `atrium_v2_local`, UTF8; CONNECT and TEMPORARY revoked from PUBLIC; used by the backend run below |
| Local backend suite | **1532 passed, 1 skipped, 0 failed, 0 errors**; 41 test files reported results. The skip is the Windows symbolic-link permission test (it passes in Linux CI). The test network guard recorded no non-loopback connection attempt. Evidence: Local tests |
| Working database after the run | Snapshot and table write counters unchanged |
| Local frontend suite | Not run at this checkpoint (frontend evidence is CI only: 401 passed) |
| Repository | Clean at this checkpoint: no tracked file modified at `fb26e15`. This roadmap itself was untracked then, and stays untracked until a commit is approved |
| Local servers | Backend and frontend running; used in a real browser by the owner (four demo bookings created through the app, 2026-12-13) |
| Demo bookings | Read-only QA 2026-12-13: four confirmed bookings in their intended rooms, plus three cancelled duplicates (history kept) |
| Brevo end-to-end test | 2026-12-13, on a temporary database `atrium_v2_brevo_test` and a second backend on port 8001: registration, Brevo email, password setup and sign-in passed; the used link was refused. The database was then dropped and the test files removed; `atrium_v2_registration` was never connected to |

### 12.4 Where details live

| Topic | Document |
|---|---|
| API contracts, settings, Google behaviour | `README.md` |
| Deployment, Neon migration rules, Brevo, first admin (P0–P5) | `DEPLOYMENT.md` |
| Original V2 design and rationale | `docs/V2_SPEC.md` |
| Cycle evidence | `docs/*CYCLE*.md` |
| Room Discovery decisions | `docs/ux/ROOM_DISCOVERY.md` (atrium-ux, uncommitted) |
| Production migration helper and review | `C:\Users\HP\atrium-neon-preflight\production-0012\` (outside Git) |

## 13. Outstanding decisions

| # | Decision | Recommendation on record | Needed before |
|---|---|---|---|
| D1 | Classroom's real capacity, description and amenities | Local: capacity 20 and amenities set through Admin (2026-12-13), description intentionally empty. Production: Classroom left unchanged on 2026-12-13 (capacity unset); do not invent; an admin enters real values | Classroom shown as a confirmed match in Find a Room |
| D2 | Provision Meeting Room, Workspace and Focus Room in **production** (through Admin, as R6), and when | **Decided and done 2026-12-13:** created through Admin with capacities 10, 6 and 4; no descriptions or amenities | — |
| D3 | Approve booking editing / rescheduling (workstream H, section 11.1) for implementation, after its design phase decides the precise scope (end time only, time, room, details), employee and admin permissions and acceptance criteria. **Already decided 2026-12-13:** accepted as a future enhancement for planning and design; not in V2; no delivery date | Design phase first, using the V2_SPEC B.1 room-move rules as input; not part of V2 | Any implementation work on workstream H |
| D4 | Employee management in the app: which of list, deactivate/reactivate, role grant/revoke, password reset | No recommendation on record | Any employee-admin work |
| D5 | Company booking policies: office hours, working days, maximum length, advance limit | Set `MAX_ADVANCE_DAYS` once confirmed (DEPLOYMENT §10) | Production policy enforcement |
| D6 | Password reset procedure (self-service email, admin-initiated, or owner-run script) | A reviewed owner-run procedure first (DEPLOYMENT §12) | Accounts that lose their password |
| D7 | Google OAuth app type: Internal Workspace app, or External "In production" | Avoid "Testing" (7-day tokens) | Turning sync on |
| D8 | Backfill: create events for future confirmed bookings made while sync was off | Bounded, admin-run, future bookings only (V2_SPEC B.10 #12) | Turning sync on in an environment that has bookings |
| D9 | Admin-facing sync tools (health detail, bulk retry, re-verify) and a production path for the operator scripts | None approved | Operating sync in production |
| D10 | Separate database roles to protect the audit trail (S9) | Proposed | Claiming the audit trail is tamper-resistant |
| D11 | Find a Room Phase 2 (backend finder) | **Moot:** Find a Room cancelled 2026-12-13 (section 4.3) | — |
| D12 | Move `docker-compose.yml` to PostgreSQL 18 | V2_SPEC B.10 #9 decided 18 for local and CI | Local parity work |
| D13 | Room display order other than alphabetical | Keep alphabetical (R8) | — |
| D14 | `scripts/admin_role.py` refuses port 5432, but the native local database runs on 5432; whether the tool should support that case through a reviewed change, or one-off audited scripts remain the local method | None recorded | The next local role change |
| D15 | Enable registration in production (`REGISTRATION_ENABLED=true`) for a real Brevo registration through Render, or leave it off by a recorded decision (section 15.2 #4) | **Decided 2026-12-13:** production delivery verified in a controlled window, then **off by default** until the owner decides the employee onboarding policy | Opening registration to employees |
| D16 | Move hosting from Render Free to Northflank | Investigated 2026-12-13: Sandbox plan always on, needs a payment card, and the provider says it is not for production; not approved | Any hosting change |

## 14. Ordered completion roadmap

No dates are set. Phases are ordered by dependency; a phase starts only after its
prerequisites. Owner-only steps are marked **(owner)**.

### Phase 0: Records (documentation only)

1. Add this document.
2. Correct stale records: README header and "Known limits" line (C7, C8); DEPLOYMENT §9
   status (PR #1 merged and deployed, C5).
3. Update the assistant memory note about `atrium-g15` (C13).

Acceptance: no document states a status that this one contradicts; every change shown as
a full diff and approved before it is applied.

### Phase 1: Production go-live checks (owner)

Depends on: nothing further (code is deployed). Independent of the local demonstration
(phase 2); phases 1 and 2 can run in either order.

1. Confirm Auto-Deploy is off on the live service (DEPLOYMENT §9 step 7). (Done
   2026-12-13: off, owner-verified.)
2. Smoke tests (§9 step 11): health, sign-in, book and cancel, employee sees the Admin
   notice and gets 403. (Done 2026-12-13: all passed; one cancelled "Smoke test"
   booking stays in history.)
3. Provision the first Office Administrator (§12, P0–P5); check Admin views and the single
   audit row. (Done 2026-12-13: Faheem Hashim; audit row verified.)
4. Decide D1 and D2; if approved, add the three rooms through Admin and enter Classroom's
   real details. (D2 done 2026-12-13: three rooms added; Classroom left unchanged, D1 open.)
5. Brevo verification (§7); then, with approval, enable registration and test it end to
   end. (Done 2026-12-13 in a controlled window: delivery, registration, password and
   sign-in; registration disabled again. Production link replay not separately verified.)
6. Optional: client IP header checks (§3).

Acceptance: each step's expected result recorded (outcomes only, no personal data or
secrets); this document's sections 9 and 12.2 updated.

### Phase 2: Local supervisor demonstration

Depends on: nothing. Runs only on the local database `atrium_v2_registration`; never
touches production.

**A local demonstration is not production readiness.** It shows the product working on
this laptop with real backend data. Production readiness is phase 1 (owner checks on
Render and Neon), and production rooms and administrators are provisioned there
separately (D2). Nothing done locally counts as Production evidence.

Done:

* Local account promoted to Office Administrator, audited (section 12.3).
* Local backend suite run against `atrium_v2_registration_test`: 1532 passed, 1 skipped.

Remaining, in order:

1. **Done 2026-12-13.** Create Meeting Room, Workspace and Focus Room through Admin →
   Rooms with the values in R3–R5.
2. **Done 2026-12-13.** Verify, read-only, all four rooms and their details through
   `GET /api/v1/rooms` and the database (three new `room.create` audit rows; account,
   sessions and other rows preserved).
3. **Done 2026-12-13.** Add representative sample bookings through the app (not by
   SQL), across several rooms and days, including one cancelled booking.
4. Review desktop and phone screenshots of the Schedule (Day and Week), New booking,
   My Bookings, Admin and the sign-in screens.
5. Run the final employee and administrator smoke tests: sign in, book, conflict (409),
   cancel; admin views, cancel with a reason, room edit, audit trail.

Acceptance: each remaining step recorded with its outcome; four rooms returned by the
API; no step marked done without its evidence.

### Phase 3: UX integration (**done** 2026-12-13: `88ce418` in PR #3, deployed in `42fc1e7`)

Depends on: phase 2 steps 1–2 (real four-room data to check against).

1. Bring UX Batches 1–2 (section 10.2) onto a new branch from the current
   `deploy/render-neon-brevo`, resolving overlaps in favour of `fb26e15`'s safety
   behaviour; show the full diff for approval.
2. Validate: all existing tests plus the batch tests; CI on the pull request.
3. Visual check in a real browser by the owner (screenshots at phone, tablet and desktop
   widths) against the four real rooms.
4. Remaining polish only where screenshots show a defect; no new features.

Acceptance: I1–I8 resolved on the merged branch; CI green; no regression in the `fb26e15`
dialog behaviour; owner's visual sign-off.

### Phase 4: Find a Room, Phase 1 (frontend) (**cancelled** 2026-12-13)

Cancelled by the owner (section 4.3): not part of V2 and not a release blocker. The steps
below are kept as a record only.

Depends on: phase 3 (shared calendar and dialog code settled).

1. Commit `docs/ux/ROOM_DISCOVERY.md` into the main line.
2. Implement F1–F7, with tests proving the request rules (only a date change fetches).
3. Evaluate with the owner; then decide D11.

Acceptance: an employee can search by date, start, duration, people and amenities, see
grouped and ranked results with reasons, get alternatives when nothing fits, and book
through the existing dialog; unknown capacity never shown as a match; the server remains
the guarantee (409 handled).

### Phase 5: Google Calendar go-live

Depends on: decisions D7 and D8 (and D9 for operations); phase 1 complete.

1. Owner confirms the spare Google account and the rehearsal calendar (GC1); the primary
   account is never used. Then a throwaway calendar rehearsal: create, cancel, retry,
   hand-deleted event with restore off, then on.
2. Backfill, if approved (D8), as a separately reviewed, bounded procedure.
3. Production secrets in Render (owner), then the real calendar.

Acceptance: each rehearsal result recorded as External verification; health `ok`; no
event for a cancelled booking after the F3 window; documented recovery for a revoked
token.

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
record and phase.

Workstream H, Booking Management — Editing & Rescheduling (section 11.1), is accepted
for planning and design only. Its design phase may run when the owner chooses; its
implementation enters this phase only after D3 is decided. It has no delivery date and
does not affect phases 0–6 or section 15.

## 15. Final acceptance criteria

Local supervisor-demo readiness is Phase 2's acceptance and implies neither.

Each criterion below must hold with the evidence named.

### 15.1 Approved V2 scope complete

1. Employees can sign in, view Day and Week schedules, book, view details, see upcoming and past/cancelled bookings and cancel, on phone,
   tablet and desktop (Local tests in CI, and owner browser check).
2. Admins can manage rooms, see and filter all bookings, cancel with a reason, view
   utilisation, policies and the audit trail (Local tests in CI; owner browser check).
3. Every item in section 13 is decided or explicitly carried forward.
4. This document matches the repository and production.

### 15.2 Production go-live ready

Status 2026-12-13: **met** for the deployed milestone (each item below). This does not
complete V2: section 15.1 and the open decisions in section 13 remain.

1. Production runs the merged code at revision 0012 or later, with smoke tests recorded
   (Production). **Met:** `42fc1e7`, checks recorded in section 9.
2. At least one Office Administrator exists in production, provisioned with its audit
   row (Production). **Met:** Faheem Hashim, 2026-12-13.
3. Production has the four approved rooms with real capacities and amenities, or a
   recorded decision explains any exception (Production; D1, D2). **Met with a recorded
   exception:** four rooms; Classroom's capacity left unset and no amenities entered, by
   the owner's decision (D1 open).
4. Registration is either enabled after Brevo verification (External verification) or
   deliberately left off by a recorded decision. **Met:** verified, then off by decision
   (D15).
5. Google Calendar is either verified on a real calendar (External verification) or
   deliberately left off by a recorded decision. **Met:** off by decision; go-live is a
   separate future decision (phase 5).
6. CI passes on PostgreSQL 16 and 18.7 and the frontend checks, on the code that is
   deployed. **Met:** run `49147834964` on `42fc1e7`.

## 16. Development and safety rules for Claude Code

These rules come from the owner's standing instructions and the project's history.

**Process**

1. Read this document first; then verify any status it gives against the code before
   relying on it.
2. Build every proposed change in the session scratchpad and show the **complete diff**
   in chat; apply only after explicit approval, one logical group at a time; verify the
   applied file is byte-identical; then run Ruff (backend) and show `git diff`.
3. Never stage, commit, push, merge or open a pull request unless the owner asks in that
   task. Commits are authored as the owner. Work on a branch, never directly on
   `deploy/render-neon-brevo`.
4. Do not invent features, capacities, policies or data. Unknown stays unknown.
5. Report evidence with the labels at the top of this document; never describe mocked
   as real, local as production, or zero CI checks as passing.

**Databases and migrations**

6. Never connect to Neon. Every Neon step is owner-run, with the reviewed helper, URL at
   a hidden prompt. Never run `alembic` against Neon. Production migration work outside
   the reviewed helper is rehearsal-only.
7. Never modify migrations 0001–0012. New schema changes are new revisions, reviewed in
   full, with up/down tests, and must consider that the next Neon migration applies them
   to production.
8. Tests run only against a database whose name ends in `_test`, verified (host, port,
   database, user) before running; `TEST_DATABASE_URL` is set in the process environment
   only.
9. Never reset, drop, truncate or recreate a working database; snapshot row counts
   before and after any local write.
10. Rooms are created through Admin with an audit row, not by migrations (R6).

**Secrets and services**

11. Never read or modify `.env` files; never print credentials, tokens, password hashes,
    session tokens or database URLs; never use `PGPASSWORD`.
12. Do not contact Render, Neon, Brevo or Google unless the task explicitly authorises
    it; read-only GitHub queries are acceptable for status.
13. Real email and real Google Calendar actions require the owner's explicit go-ahead.

**Shell and environment**

14. Shell commands that delete, copy or start containers use `set -euo pipefail`,
    validate exact paths before any `rm`, verify each copied file, never copy a `.env`,
    and use disposable, loopback-only containers.
15. Do not touch other worktrees (`atrium-ux`, `meeting-room-booking`,
    `atrium-release-fixes`, CI worktrees) unless the task names them. Never use a bare
    `git stash`; the stash is shared.
16. Do not install dependencies without showing that existing ones cannot do the job.
17. Preserve the `fb26e15` booking-dialog safety behaviour and its tests in any UI work.
18. Never modify the protected worktree `C:\Users\HP\atrium-g15` or its running demo;
    development happens in `C:\Users\HP\atrium-g15-next`. Never use the demo database
    `atrium_v2_registration` for development tests, and never copy a `.env` between
    worktrees.

## 17. Historical project context and reconciliation

**HAAC Projects 0.1, 0.2 and 0.3** are the owner's earlier ChatGPT project conversations
about Atrium. They are not repository files, branches or documents, and no tool in this
project can read them. Their decisions enter this document only as the owner states
them; a decision is not treated as missing merely because it is not in Git. Where they,
this document and the code disagree, the disagreement is recorded here, not resolved by
assumption.

| # | Decision or fact | Source | Roadmap reference | Implementation evidence | Result |
|---|---|---|---|---|---|
| HC1 | Google Calendar rehearsals use a separate, spare Google account; the primary account is never used for testing; account and calendar confirmed before any real Google action | Historical project context; restated by the owner 2026-12-13 | GC1 (4.6), 7.2, phase 5 | README "Live testing uses a dedicated test account and calendar only"; no real Google action has taken place | Agrees |
| HC2 | Find a Room: design approved, implementation pending (later **cancelled** by the owner, 2026-12-13) | Owner, 2026-12-13 | 4.3 (F1–F9), phase 4, D11 | No `/find` page or finder endpoint at `6a13f73` | Agrees |
| HC3 | Booking editing and rescheduling: future enhancement for planning and design only; D3 is the implementation gate | Owner, 2026-12-13 | B7, 11.1, D3 | No edit endpoint or UI | Agrees |
| HC4 | Employee management needs an owner decision | Owner, 2026-12-13 | 6.2, D4 | No employee-management endpoints | Agrees |
| HC5 | Other deferred features keep their original classifications | Owner, 2026-12-13 | 11 | None built | Agrees |
| HC6 | G1.5 exists; real account connection and external event verification outstanding; sync off; not to be rebuilt | Owner, 2026-12-13 | 7.1, 7.2 | Code; production health reports `calendar_sync: off` (2026-12-13) | Agrees |
| HC7 | Production administrator and production rooms pending; Render Free cold starts accepted | Owner, 2026-12-13 | 9, 6.3, D1, D2; section 1 | Production: health only | Agrees |
| HC8 | Northflank investigated, not approved | Owner, 2026-12-13 | 9, D16 | No configuration for it in the repository | Was absent; added by this reconciliation |
| HC9 | Brevo verified locally; production key, IP ranges and settings deployed; production delivery untested; registration off | Owner, 2026-12-13 | 5.1, 9, 12.2, D15 | Production `GET /auth/registration`: `{"enabled":false}` (2026-12-13) | Section 9 said "Not verified"; updated by this reconciliation |
| HC10 | Local completion: four rooms, administrator and audit, four demo bookings, backend 1532 passed + 1 skipped, CI 1533 backend and 401 frontend | Owner, 2026-12-13 | 5, 6.3, 12.3 | Read-only QA 2026-12-13; CI run `48997730610` | Agrees |

**Not available to this document** (gaps, not decisions): the individual contents of
HAAC Projects 0.1, 0.2 and 0.3 beyond HC1; which product stage each corresponds to; and
any further decision, enhancement or deferral agreed there and not yet restated by the
owner. Each is added here only when the owner supplies it.
