# Atrium future scope and improvement plan

**Status of this document: a proposal awaiting approval.** Written 2026-12-31 from a
read-only assessment of the code at `46d429b` (application code of `42fc1e7`), the
documentation on the `docs/atrium-documentation-review` branch, and public sources. It
approves nothing, changes no decision and marks nothing as built. Every item in sections
7 to 9 is a recommendation. The authority for status and decisions remains
[ATRIUM_MASTER_ROADMAP.md](ATRIUM_MASTER_ROADMAP.md); where this document and the roadmap
differ about what is decided, the roadmap is right.

**Progress note, 2026-12-31 (later the same day).** The assessment below is still the
one made from `46d429b`, and its findings and line numbers describe that code. Since
then some of its proposals have been implemented on a feature branch,
`feat/atrium-ux-foundations` at `43a7e51`: findings U4, U6, U7 and U11 of FS-5, and
stages A, C1 and C2 of FS-7. That branch is pushed but **not merged and not deployed**,
so everything this document says about production and about the deployed code still
holds. FS-5 and FS-7 each carry a "Progress" row, and the roadmap's section 12.5 holds
the commits and the local test evidence. The same day FS-13 was added, a design-first
proposal for a personalised appearance that the owner accepted for design and
prototyping only (roadmap D18).

Proposals here are numbered **FS-1 to FS-13** so that they cannot be confused with the
roadmap's decisions (D1 to D18), security items (S1 to S12) or earlier UX proposals
(P7 to P9).

**How the assessment was done**

- The frontend and backend source were read in full; nothing was run, built, installed
  or changed. No test suite was executed for this document.
- Production was not contacted. Every statement about production comes from the dated
  records in the roadmap and [DEPLOYMENT.md](../DEPLOYMENT.md) and needs owner
  verification before anyone relies on it.
- Findings cite a file and, where it was checked, a line. Line numbers are from
  `46d429b` and will drift.
- "Verified" means read in the code. "Inferred" means reasoned from the code without
  observing it running. Section 13 lists what could not be verified.

Related documents: [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_MODEL.md](DATA_MODEL.md),
[API_REFERENCE.md](API_REFERENCE.md), [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md),
[DEVELOPMENT.md](DEVELOPMENT.md), [REFERENCE.md](REFERENCE.md).

## Contents

- [1. Executive assessment](#1-executive-assessment)
- [2. Current product status](#2-current-product-status)
- [3. UX and UI findings](#3-ux-and-ui-findings)
- [4. Architecture and engineering findings](#4-architecture-and-engineering-findings)
- [5. Security, reliability and operational gaps](#5-security-reliability-and-operational-gaps)
- [6. External research and references](#6-external-research-and-references)
- [7. Prioritised improvement opportunities](#7-prioritised-improvement-opportunities)
- [8. Proposed product direction](#8-proposed-product-direction)
- [9. Practical implementation roadmap](#9-practical-implementation-roadmap)
- [10. Free technology and tooling recommendations](#10-free-technology-and-tooling-recommendations)
- [11. Risks, dependencies and decisions requiring approval](#11-risks-dependencies-and-decisions-requiring-approval)
- [12. What Atrium should avoid building](#12-what-atrium-should-avoid-building)
- [13. Limitations and unverified findings](#13-limitations-and-unverified-findings)

## 1. Executive assessment

**Atrium's booking core is finished and good. What is unfinished is everything that
keeps a small service running after its author stops watching it.**

The part of the product that most systems get wrong is right here. Double booking is
impossible at the database level, the Google Calendar sync can neither block nor undo a
booking, sessions and throttling are carefully built, and the interface has real
accessibility groundwork. None of that needs rework, and section 4.1 lists it so that
nobody "improves" it by accident.

The weaknesses are of a different kind:

1. **The service depends on one person doing manual work on a schedule.** Calendar sync
   stops about every seven days unless the owner renews a token. A forgotten production
   password has no remedy. No backup or snapshot of current data is recorded, so only
   the last six hours can be restored. Deactivating an
   account, granting a role and applying the next migration all need hand-run SQL or a
   procedure that does not yet exist.
2. **Failures are quiet.** One permanently failed sync row keeps health at `degraded`
   for ever, so the word stops meaning anything. An administrator cannot see or retry
   failed syncs. Nothing alerts anyone.
3. **The daily experience has a handful of sharp edges** that are cheap to remove: the
   whole app blanks to "Loading…" every time the window regains focus, a slow read is
   reported as "your change may still have been saved", form errors are not announced,
   and the sign-in page tells people to ask an administrator for something no
   administrator can do.
4. **Two capabilities are missing that users will expect within weeks of real use:**
   changing a booking without cancelling it, and recovering an account.

**What Atrium should become next** is a tool the office can run without its developer:
self-recovering where possible, visibly broken where not, and complete for the ordinary
life of a booking and of an account. That is a smaller ambition than a feature list and
it is the right one for four rooms. Only after that is true should it grow, and then in
one direction that real use would justify: recurring bookings.

**Zero additional cost is a strict requirement of this plan, not an estimate.** Seven of
the thirteen proposals use only what Atrium already has. The other six are free on a
condition that has not been confirmed, such as secure storage already existing or the
repository staying public. Section 10 lists every condition and what happens if it does
not hold: the proposal is reduced or stops. Nothing is to be paid for, and no trial or
payment card is involved.

**Before any of it, two production settings should be checked by the owner** (FS-3).
If they are wrong, sign-in could be blocked for everyone or registration could be open
to anyone. Both are unverified, and neither is development work.

## 2. Current product status

This section separates what exists from what is planned. It adds no status that the
roadmap does not already carry; it is a reading aid.

### 2.1 Implemented (verified in code)

| Area | What exists |
|---|---|
| Accounts | Sign-in and sign-out; optional self-registration by emailed link; server-side sessions; database-backed sign-in throttling |
| Schedule | Day view of all active rooms; Week view of one room (desktop and tablet); a one-room agenda on phones; room details popover |
| Bookings | Create, view, cancel; My Bookings ("Upcoming", "Past & cancelled"); conflict handling that clears the chosen time and refreshes |
| Administration | All bookings with filters and paging; cancel on someone's behalf with a reason; create, edit, deactivate and reactivate rooms; utilisation; audit trail; read-only booking rules |
| Google Calendar | One-way sync to one shared calendar with leases, retries, hand-deletion checks and a per-booking "Try again" for the booker |
| Operations | Two health endpoints; start-up configuration checks; CI on PostgreSQL 16 and 18.7 plus frontend checks |

Routes: `/login`, `/signup`, `/register/complete`, `/`, `/bookings`, `/admin`
(`frontend/src/App.tsx`). The API has 25 operations
([API_REFERENCE.md](API_REFERENCE.md)).

### 2.2 Partially implemented

| Item | What is missing | Evidence |
|---|---|---|
| Admin view of calendar sync | The admin bookings API returns `calendar_sync` per booking, but the Admin page never shows it and has no retry | `frontend/src/api/types.ts`, `frontend/src/pages/AdminPage.tsx`; roadmap section 7.2 |
| Booking rules for employees | The server enforces optional limits; the booking form cannot read them (`GET /admin/policies` is administrator-only and has no frontend caller) | `backend/app/bookings/rules.py:86-96`, `backend/app/api/admin.py:433` |
| Audit trail | Shows the latest 100 entries with no paging, filter or export; only administrator actions are audited | `frontend/src/pages/AdminPage.tsx:918` |
| Utilisation | Narrower than first designed; applies today's office hours to the past | Roadmap section 6.2 |
| Restoring hand-deleted calendar events | Built behind a setting that is off | Roadmap section 7.1 |

### 2.3 Not built

Editing or rescheduling a booking; password reset or change; employee management; role
management in the app; any email other than registration; recurring bookings; a
multi-room calendar endpoint; single sign-on. The API has no `PATCH` for bookings
(`backend/app/api/bookings.py` defines create, list, get, cancel and re-sync only).

### 2.4 Cancelled, and staying cancelled

**Find a Room** was cancelled on 2026-12-13 (roadmap section 4.3). This assessment
looked for evidence that would justify reopening it and found none. With four rooms the
desktop Day view already answers "what is free at 14:00" at a glance.

One related observation is recorded without a recommendation: on phones the schedule
shows one room at a time, and the room picker lists capacity and amenities but not
availability (`frontend/src/components/schedule/RoomPickerDialog.tsx`), so comparing
rooms on a phone means opening each. If real use shows this hurts, the smallest remedy
is a "free now / next free at" line per room in the existing picker, which is not a
finder. That is noted for observation, not proposed.

### 2.5 Decisions already open

The roadmap's section 13 holds eighteen decisions (D1 to D18; D18 was added after this
assessment, for FS-13). The ones this plan depends on are
D3 (editing), D4 (employee management), D5 (booking policies), D6 (password reset),
D7 and D17 (Google OAuth arrangement and ownership), D8 (backfill), D9 (admin sync
tools), D10 (database roles) and D15 (onboarding). Section 11 maps each proposal to them.

### 2.6 A note on the reference screenshots

A local, untracked folder `reference-screenshots/` holds four images of an older
interface (a blue sidebar layout titled "Meeting Room Booking" with one "HQ Meeting
Room"). They do not show the current product and were not used as evidence. They are
not part of the repository and should stay out of it.

## 3. UX and UI findings

Judged from the code, against Nielsen's usability heuristics, WCAG 2.2 level AA and the
WAI-ARIA Authoring Practices (sources in section 6). Severity reflects user impact, not
effort.

### 3.1 Findings

| # | Screen or component | Observed problem | Impact | Practical improvement | Severity |
|---|---|---|---|---|---|
| U1 | Booking details (`components/bookings/BookingDetailsDialog.tsx`) | The only actions are "Cancel booking" and "Close". Changing a title, a time or an attendee count means cancelling and rebooking | The slot is open to others in between; history shows a cancellation that was really a correction. The largest gap in the core journey | Workstream H (roadmap 11.1), starting narrow: see FS-8 | High |
| U2 | Sign-in (`pages/LoginPage.tsx:102`) and the "account exists" email (`backend/app/auth/registration.py:172`) | Both say to ask an administrator to reset the password. No administrator can: Admin has bookings, rooms, utilisation and audit only | A dead end presented as an instruction (heuristic: help users recover from errors) | Build recovery (FS-6). Until then, change the wording to something true | High |
| U3 | App shell (`components/ProtectedLayout.tsx:30-31`, `auth/sessionCheck.ts`) | On every return to the window the pages are set `hidden` and `inert` behind "Loading…" while `/auth/me` is re-checked. Scroll is restored; keyboard focus inside the hidden pages is not | A flash on every tab switch; on a cold server, "Loading…" instead of the schedule the user was reading. Focus loss affects keyboard and screen-reader users | Keep the pages visible and replace them only if the returned employee differs (the cache clear and keyed shell already handle that case), or show the loader only after a short delay | Medium-high |
| U4 | Slow and failed requests (`api/client.ts:40-43, 108, 152-159`; `lib/useSlowNotice.ts:8`) | The slow notice promises "up to a minute; there is no need to reload", but every request aborts at 30 seconds, and a timeout (status 0) is deliberately never retried. The one timeout message, "Your change may still have been saved", is also shown for reads | During a cold start the app contradicts itself, and a slow schedule load warns about a change the user never made | Separate read and write timeout messages; retry timed-out reads | Medium |
| U5 | New booking (`components/bookings/NewBookingDialog.tsx`) | The form offers every end time to the end of the free stretch and a date with a minimum but no maximum. The server may enforce a maximum length and an advance limit | Once D5 is decided and the limits are set, users will be offered options that are then refused with a `422` | Give employees the limits (for example in the availability response) and cap the date and end options (FS-9) | Medium |
| U6 | All forms | No form moves focus to the first invalid field or to its error summary; field errors are not live regions (`components/ui/Field.tsx`). On phones the booking conflict alert renders at the top while the user is at the pinned button at the bottom | A screen-reader user hears nothing after a failed submit; a phone user may not see why "Book room" did nothing (WCAG 3.3.1, 4.1.3) | On failure, focus the first invalid field or the alert | Medium |
| U7 | Admin, cancel on someone's behalf (`pages/AdminPage.tsx:376-384`) | The response carries the calendar outcome, but the page always shows a plain success message. The toast is mounted conditionally (`AdminPage.tsx:77`), unlike the always-present live region the Toast component documents | A calendar event that could not be removed is invisible to the administrator; the confirmation may not be announced | Reuse the note and tone the employee paths already use; mount the toast unconditionally | Medium |
| U8 | Schedule, "Go to date" (`components/schedule/ScheduleControls.tsx:95-111`) | A fully transparent native date input is laid over a button face, and every valid intermediate value navigates at once | A keyboard user types into segments they cannot see, and the page jumps while they type | Show the field when focused by keyboard, or commit on blur or Enter | Medium |
| U9 | My Bookings and booking details (`lib/rooms.ts:51`) | Rooms are looked up from the active-rooms list, so a booking in a deactivated room shows "Room no longer available" in place of the room's name. Deactivation keeps bookings by design | An employee holds a confirmed booking with no room named | Return the room's name on the employee's booking, as the admin booking already does | Medium |
| U10 | Desktop grid on touch devices (`components/schedule/CalendarGrid.tsx:336`) | Free slots are `text-transparent` until hover or keyboard focus, and the grid is used from 640px | On a tablet, free time is blank with no visible affordance | Show a faint marker where the device has no hover | Medium (inferred) |
| U11 | Admin dialogs (`pages/AdminPage.tsx`) | Cancel, room edit and deactivate dialogs can be closed while saving; only the booking dialog passes `closeDisabled` | The change may succeed with no confirmation shown | Apply the booking dialog's rule to all saving dialogs | Medium |
| U12 | Admin, All bookings (`pages/AdminPage.tsx:304`) | Search sends a request per keystroke; filters and page are not in the URL, unlike every other screen; no check that "from" precedes "to" | Wasted requests on a small instance; a filtered view cannot be shared or restored | Debounce; keep filters in the URL | Low-medium |
| U13 | Schedule notice (`pages/SchedulePage.tsx:229`) | "X is no longer available for booking" uses the success tone | A loss shown with a green tick | Use the warning tone | Low |
| U14 | Room form (`pages/AdminPage.tsx:550, 578`) | Validation allows 80 characters, the input allows 120 | A user can type a name the form then rejects | One limit | Low |
| U15 | Cross-screen consistency | Page titles differ in size between Schedule and the other pages; three different controls express "choose one of a few" (pressed pills, a segmented control, tabs); schedule components use one-off font sizes and radii beside a documented scale | The screens read as built at different times | Fold into ordinary maintenance; not worth a project | Low |
| U16 | Navigation | Route changes neither move focus nor announce the new page; the public pages do not set a page title | Screen-reader users are not told the page changed (WCAG 2.4.2) | Set the title and focus the main heading on navigation | Low |

### 3.2 What was checked and found sound

- **Contrast.** Ratios computed from the tokens in `frontend/src/index.css` all meet AA:
  body text 13.6:1 on white, secondary text between 4.86:1 and 6.3:1 on every fill it
  sits on, white on the accent 5.85:1, and the booking-block edges above 3:1.
- **Target size (WCAG 2.5.8).** The smallest control found is 28px; phones get 44px.
- **Dragging (2.5.7).** Nothing in the schedule needs a drag.
- **Focus not obscured (2.4.11).** Scroll padding and explicit handling keep focus clear
  of the pinned bars.
- **Session timing.** The 12-hour fixed session is inside WCAG 2.2.1's 20-hour
  exemption.

### 3.3 What should not be redesigned

The Clay & Linen identity, the phone agenda, the native dialogs with focus return, the
roving-tabindex grid and the conflict-proof booking form are deliberate and work. No
visual redesign is recommended. FS-13, added later, is not one: it keeps Clay & Linen as
the default and explores an opt-in choice of appearance per person on the same tokens.

## 4. Architecture and engineering findings

### 4.1 Done well: do not "fix"

| Strength | Where |
|---|---|
| Double booking prevented in three layers, with the exclusion constraint as the guarantee and a correct `409` | `backend/app/bookings/service.py`, `models.py`, migration 0008 |
| Calendar sync as a transactional outbox with leases and revisions: crash-safe, safe across processes, never blocks or undoes a booking | `backend/app/calendar_sync.py` |
| Throttling in the database with keyed hashes and refunds; password hashing behind a bounded gate with no connection held | `backend/app/auth/throttle.py`, `password_login.py` |
| Start-up refuses unsafe configuration and never echoes a secret | `backend/app/config.py`, `main.py` |
| Administrator changes and their audit row in one transaction | `backend/app/admin.py` |
| Session and cache isolation between accounts in the frontend | `frontend/src/queryClient.ts` |
| A frontend with four runtime dependencies and no UI kit | `frontend/package.json` |
| CI on two PostgreSQL versions that fails on any skipped test | `.github/workflows/ci.yml` |

### 4.2 Findings

| # | Area | Finding | Why it matters | Better design | Worth it? |
|---|---|---|---|---|---|
| A1 | Calendar sync health | The backlog query counts every `failed` row with no bound, and any failed row means `degraded` (`calendar_sync.py:720-727` and the health function below it). A hand-deleted event stays failed for ever while restore is off | Health is `degraded` permanently after one old failure, so it cannot signal a new one | Count only failures for bookings that have not ended | Yes; small |
| A2 | Calendar sync, token errors | A refresh-token failure is retried like any other, so each row uses its 8 attempts in about an hour and becomes `failed`; only the booker can retry it | One missed weekly renewal turns every booking in that window into a failure each employee must fix by hand | Do not spend attempts on token-refresh failures; keep the rows pending at the longest delay, so they recover when the token does | Yes; small |
| A3 | Calendar sync, operator path | No administrator retry and no admin view of failures; the bulk script refuses remote databases by design | Recovery after an outage needs every affected employee to act (roadmap D9) | An audited "retry failed" action in Admin, reusing the existing requeue | Yes; medium |
| A4 | Background worker | The worker polls about every 15 seconds and counts the backlog every 60 seconds for as long as the process is up (`calendar_sync.py:83`) | Each poll is a database query, which keeps the database compute awake while the web service is awake (inferred; see section 6.3) | Poll quickly only while work is known to exist, otherwise rarely | Yes; medium. Do before any monitoring is added |
| A5 | Request path | A booking or cancellation waits up to 10 seconds for Google (`INLINE_WAIT_SECONDS`). The pool has no statement or lock timeout (`db.py:52-53`) | Slow Google makes booking feel slow although the booking is already saved; the frontend already polls pending states | Shorten the wait to 2 or 3 seconds; set conservative timeouts | Yes; small |
| A6 | Migrations | The reviewed production helper migrates from 0004 to 0012 only; the API never checks the schema revision | The next schema change (needed for FS-6 or FS-8) has no reviewed path, and a mismatch appears as `500` errors behind a green health check | One parametrised "current to head" helper keeping the confirmation and backup steps; a start-up revision check reported by `/health` | Yes; it blocks every feature that needs a migration |
| A7 | Sign-in cost | Argon2 library defaults; one check measured 3.0 to 3.5 seconds at 0.1 CPU with two at a time (`passwords.py:11`, `render.yaml`) | A Monday-morning burst queues and can answer `503`, on top of cold starts | OWASP's documented minimum (19 MiB, 2 iterations) is lighter; rehash on sign-in already exists | A security trade-off for the owner; not urgent |
| A8 | CI and supply chain | CI runs no Ruff, builds no image and audits no dependencies; there is no Dependabot configuration; `uvloop`, pulled in by `uvicorn[standard]` on Linux, is not pinned in `constraints.txt` | Style drift, an image that can break unnoticed, unpatched dependencies, and one unpinned package in production | FS-4 | Yes; small |
| A9 | Frontend structure | `AdminPage.tsx` is 965 lines (four views, three dialogs), `SchedulePage.tsx` 776 with DOM measurement by `querySelector`; the Admin page ships to every employee | Harder to change safely; the layout code cannot be tested in jsdom | Split Admin by view when next touched; load it lazily; cover layout with a few real-browser tests (FS-11) | Opportunistically; no rewrite |
| A10 | Time zone coupling | The office zone and a fixed `+03:00` are constants in `frontend/src/lib/time.ts`; the API's own `timezone` field is ignored | A backend zone change would silently desynchronise | Read the zone from the API | Low; only if the zone could ever change |
| A11 | Request volume | Day view makes one request per room, Week view seven, and each return to the window re-checks the session then refetches | Fine at four rooms; it multiplies cold-start latency | A combined endpoint was designed (`GET /calendar`) and deferred. Leave deferred unless measurements say otherwise | Not now |
| A12 | Email | Registration emails are sent once with no retry and no overall daily ceiling; limits are per address and per source only | A burst could exhaust the provider's daily allowance (section 6.3) | A global daily counter in the existing throttle table | Yes when a second kind of email is added |
| A13 | Leftovers from V1 | A default HQ room id, a `ROOM_NAME` setting that must match the stored name, the product name "Meeting Room Booking" in emails (`auth/registration.py:31`), one-shot scripts pinned to old revisions | Small traps for a new maintainer | Rename the email product name; archive the one-shot scripts | Low; tidy when nearby |

**What is deliberately not recommended:** splitting the service, adding a queue or a
cache, introducing a repository layer, a state library or a component kit. One process
and one database are the right size for this product.

## 5. Security, reliability and operational gaps

The [operations runbook](OPERATIONS_RUNBOOK.md#operational-gaps) already lists thirteen
gaps. This section ranks the ones that matter most and adds what the code review found.

| # | Gap | Evidence | Consequence | Proposal |
|---|---|---|---|---|
| G1 | **Calendar sync stops about every seven days** unless the owner renews the token | Roadmap D7, D17; DEPLOYMENT section 13 | The integration is unreliable by design while the OAuth app is in Testing | FS-1 |
| G2 | **No recent recovery point and no tested restore** | Runbook gaps table; DEPLOYMENT section 13 | Point-in-time restore reaches back six hours. Beyond that, recovery needs a snapshot, branch or dump taken at the right time, and none newer than the pre-migration branch is recorded | FS-2 |
| G3 | **Sign-in throttling may count everyone as one address.** *Unverified in production* | `render.yaml` sets neither `CLIENT_IP_HEADER` nor `TRUSTED_PROXIES`; the fallback is the connecting peer (`auth/throttle.py:97-99`); the check in DEPLOYMENT section 3 is recorded as not done | If unset in production, 50 failed sign-ins in 15 minutes from anyone would refuse sign-in for everyone, repeatably, and registration would be capped globally. An availability risk | FS-3, first |
| G4 | **Registration was left on** with the domain list as the only gate. *Unverified in production* | Roadmap D15; `config.py:236` | If no domain list is set, anyone who can receive email can create an account and read every booking title and booker name. A confidentiality risk | FS-3, first |
| G5 | **No account recovery, deactivation or role management in the app** | Roadmap D4, D6 | A forgotten password is a dead end; offboarding needs database access | FS-6 |
| G6 | **No dependency or secret scanning** on a public repository | No `.github/dependabot.yml`; CI has no audit step | Known vulnerabilities arrive silently | FS-4 |
| G7 | **The audit trail is not tamper-resistant against the application's own role** | Roadmap S9, D10 | The append-only claim holds only against row statements | Already proposed in the roadmap; unchanged here |
| G8 | **No retention policy and no way to erase a person** | [DATA_MODEL.md](DATA_MODEL.md#deletion-and-retention): `RESTRICT` keys block deleting an employee with bookings | An organisational and possibly legal question, not an engineering one | A supervisor decision; no build proposed |
| G9 | **No monitoring or alerting** | Runbook section 10 | Problems are found by people noticing | Not proposed as a service (section 12). FS-7 makes health trustworthy and visible to administrators instead |
| G10 | **Sessions are not rotated and there is no "sign out everywhere"** for the user | `auth/sessions.py`; fixed 12 hours | Low risk at this scale; relevant once password change exists | Fold into FS-6: changing a password ends other sessions |

Security practices already in line with OWASP guidance (section 6.2): Argon2id above the
documented minimum, opaque 256-bit session tokens stored hashed, `HttpOnly`, `Secure`,
`SameSite=Lax` cookies, generic sign-in errors, per-account throttling, and an origin
check on state-changing requests.

## 6. External research and references

All sources were accessed on **2026-12-31**. "Fact" is what the source states.
"Assessment" is this document's judgement. Where a page could not be opened, that is
said. Research was done through a fetch tool that summarises pages, so short quotations
are verbatim fragments and the rest is close paraphrase.

### 6.1 Comparable products

| Source | Fact | Assessment for Atrium |
|---|---|---|
| MRBS, [github.com/meeting-room-booking-system/mrbs-code](https://github.com/meeting-room-booking-system/mrbs-code) (GPL-2.0, PHP; undated) | Day, week and month views; "flexible repeating bookings"; reports; email to room administrators | The closest analogue. Its rooms-as-columns day view is what Atrium already has. Its one feature Atrium lacks and users expect is repeating bookings. Ideas only; the licence and language rule out reuse |
| LibreBooking, [github.com/LibreBooking/app](https://github.com/LibreBooking/app) and its [administration guide](https://librebooking.readthedocs.io/en/latest/ADMINISTRATION.html) (GPL-3.0, PHP; undated) | Buffer time, minimum and maximum duration, minimum notice, maximum advance window, blackout times, quotas, approval, check-in with automatic release, per-resource iCalendar feeds, purchasable credits | The best catalogue of booking rules. Atrium already has the proportionate ones (maximum length, advance limit, office hours) as unset options. Quotas, approval, credits and waitlists are for larger or paid venues |
| Google Workspace, [Release unused meeting rooms](https://knowledge.workspace.google.com/admin/calendar/release-unused-calendar-meeting-rooms) (updated 2026-12-17) | Releases a room when all but one guest decline; never within 30 minutes of the start, for meetings over 4 hours or for large rooms; paid editions only | Based on guest replies, which Atrium does not have. The transferable lesson is the guard rails, not the feature |
| Microsoft Places, [check-in and auto-release](https://learn.microsoft.com/en-us/microsoft-365/places/room-desk-booking/enable-checkin-auto-rooms) (updated 2026-08-25) | "If no one checks in within a configurable time window, the space releases automatically"; default 10 minutes; Microsoft recommends it only where rooms have devices "to ensure that all users have a way to check in"; needs paid licences | Even the vendor warns against check-in without hardware at the door. Atrium has none |
| Cal.com / Cal.diy, [github.com/calcom/cal.com](https://github.com/calcom/cal.com) | Appointment scheduling, not room booking | Not a comparable |

**No-show rates.** The only figures found are vendor marketing (Density, VergeSense,
YAROOMS: roughly 25 to 40% of reservations unused), read from search results only, with
differing definitions and no independent replication. **Assessment:** not evidence that
Atrium has the problem. Atrium should measure its own behaviour before building anything
for it (section 8.3).

### 6.2 Standards and guidance

| Source | Fact | Use in this plan |
|---|---|---|
| [WCAG 2.2](https://www.w3.org/TR/WCAG22/) (W3C Recommendation, 12 December 2024) | 2.4.11 Focus Not Obscured: a focused component "is not entirely hidden due to author-created content". 2.5.7 Dragging Movements: dragging needs a single-pointer alternative. 2.5.8 Target Size: "at least 24 by 24 CSS pixels" with exceptions. 3.3.8 Accessible Authentication: no "cognitive function test" without an alternative | Section 3.2: Atrium meets these four. Its gaps are older criteria: error identification and status messages (U6), page titles (U16) |
| WAI-ARIA Authoring Practices: [grid](https://www.w3.org/WAI/ARIA/apg/patterns/grid/), [modal dialog](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/), [tabs](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/) (W3C; undated) | A grid has one tab stop with arrow-key movement; a dialog returns focus to its opener and may focus the least destructive action first | Atrium's grid, dialogs and admin tabs follow these patterns |
| NN/g, [10 Design Guidelines for Reporting Errors in Forms](https://www.nngroup.com/articles/errors-forms-design-guidelines/) (3 February 2019) | Put messages next to fields; "Don't rely on validation summaries alone"; use an icon as well as colour | Supports U6 |
| GOV.UK Design System, [Error summary](https://design-system.service.gov.uk/components/error-summary/) (2026) | Show a summary at the top, move focus to it, link each error to its field | The model for fixing U6 |
| NN/g, [Date-Input Form Fields](https://www.nngroup.com/articles/date-input/) (22 January 2017) | Calendar pickers suit dates near the present; always allow typing; "Remove illogical date options" | Supports U5 (cap the date) and U8 |
| NN/g, [Mobile Tables](https://www.nngroup.com/articles/mobile-tables/) (17 September 2017) | Keep headers visible; let users choose what they see | Atrium's one-room phone view is consistent with this |
| OWASP [Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html), [Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) cheat sheets (undated) | Argon2id minimum "m=19456 (19 MiB), t=2, p=1"; regenerate the session at sign-in; invalidate on the server at sign-out; generic errors; lockout counter "associated with the account itself" | Atrium meets these. The reset flow in FS-6 should follow the same sheets |
| [RFC 5545](https://www.rfc-editor.org/rfc/rfc5545) (IETF, September 2009) | Recurrence rules: `RRULE`, exceptions by `EXDATE`, stable `UID`, `SEQUENCE` incremented on change | The vocabulary for FS-12, if it is ever approved |
| [PostgreSQL range types](https://www.postgresql.org/docs/current/rangetypes.html) | The documentation's own example of an exclusion constraint is a room reservation | Confirms Atrium's central design is the textbook one |

### 6.3 Platform facts and free-tier limits

| Platform | Fact (source) | Consequence |
|---|---|---|
| Render | A free web service spins down after 15 minutes without inbound traffic; 750 free instance hours per workspace per month; "Other service types don't support Free instances"; cron jobs have a "minimum monthly charge of $1" ([render.com/docs/free](https://render.com/docs/free), [render.com/docs/cronjobs](https://render.com/docs/cronjobs); undated) | **No free scheduler exists on the host.** Anything periodic must run inside the web process while it is awake, or lazily on a request. This rules out reminders and timed auto-release at zero cost |
| Render, keep-alive | The terms and acceptable-use policy do not mention it; the policy prohibits attempts to "bypass, circumvent, or defeat any access or usage restrictions" ([render.com/acceptable-use](https://render.com/acceptable-use), modified 2025-08-22) | The project already forbids keep-alive pinging (DEPLOYMENT section 8). This plan keeps that rule |
| Neon | Free: 100 compute-unit hours per project per month, 1 GB storage, scale to zero after 5 minutes (cannot be disabled), "No credit card required"; when the allowance runs out, compute is suspended, not billed. History window 6 hours, "capped at 1 GB of history"; a count limit of "1 manual snapshot", beside the unqualified statement "Snapshot storage is billed at $0.09/GB-month" and, on the [pricing page](https://neon.com/pricing), "The table figures are per-project count limits, not free allowances"; scheduled snapshots "are not available on the Free plan"; 10 branches per project. For `pg_dump`: "Use an unpooled connection string" ([plans](https://neon.com/docs/introduction/plans), updated 2026-12-23; [backup and restore](https://neon.com/docs/guides/backup-restore), updated 2026-12-18; [pg_dump guide](https://neon.com/docs/manage/backup-pg-dump), updated 2026-11-04) | The six-hour window limits point-in-time restore only; a snapshot, a branch or a dump persists independently (FS-2). **Whether a Free-plan snapshot is charged is not confirmed either way, so none is recommended.** Compute kept awake around the clock at the smallest size would use roughly 180 hours a month, above the allowance (this document's arithmetic; the minimum size was not confirmed). That is the reason for A4 and a second reason against keep-alive |
| Brevo | Free plan: 300 emails a day (search results only; the pricing and help pages could not be opened) | Enough for registration and password reset. Not enough to fan out reminders safely; another reason to leave them out |
| GitHub, public repository | Standard hosted runners are free; Dependabot alerts and updates are on all plans; code scanning, secret scanning and push protection are "Available for public repositories by default"; scheduled workflows "can be delayed" and "are automatically disabled when no repository activity has occurred in 60 days" ([Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [security features](https://docs.github.com/en/code-security/getting-started/github-security-features), [workflow triggers](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)) | FS-4 is free. Scheduled workflows are too imprecise for reminders and fail silently after inactivity, so they are not a substitute scheduler |
| Google OAuth | An external app with "a publishing status of 'Testing' is issued a refresh token expiring in 7 days"; a token unused for six months also expires ([OAuth 2.0 overview](https://developers.google.com/identity/protocols/oauth2)). User type, publishing status, the 100 listed test users and the unverified-app warning: [Manage App Audience](https://support.google.com/cloud/answer/15549945). The cap of "100 new users in total" for unverified apps, and the kinds of app that need no verification: [Unverified apps](https://support.google.com/cloud/answer/7454865). What verification of a sensitive scope asks for: [Sensitive and restricted scope verification](https://support.google.com/cloud/answer/13464321). Personal mode: [Get started with the Google Auth Platform](https://support.google.com/cloud/answer/15544987) and [When is verification not needed](https://support.google.com/cloud/answer/13464323). Scope list, without categories: [Calendar API scopes](https://developers.google.com/workspace/calendar/api/auth). All undated | Confirms G1 from Google's own documentation. The remedy is a choice of user type and publishing status, not code, and **publishing is not the same as verification** (FS-1) |
| Google Calendar API | The standard tier is "Enabled by default at no cost"; quotas of 10,000 requests a minute per project. The quota page is reported to describe a paid "Scaled Tier" from 1 April 2027 above 1,000,000 requests a day on a linked billing account ([quota guide](https://developers.google.com/workspace/calendar/api/guides/quota)). The event-insert reference says "We cannot guarantee that ID collisions will be detected at event creation time" | Atrium uses a few hundred requests a day at most. The 2027 change was reported by the fetch tool and **should be re-read by the owner**; with no billing account linked to the Cloud project it cannot charge. The collision caveat matches the "best effort" wording already in the roadmap |
| Calendar feeds | Outlook refreshes a subscribed calendar about every 3 hours and it "can take more than 24 hours" ([Microsoft support](https://support.microsoft.com/en-us/office/import-or-subscribe-to-a-calendar-in-outlook-com-or-outlook-on-the-web-cff1429c-5af6-41ec-a5b4-74f2c278e98c)) | A personal `.ics` feed would lag by hours and its URL acts as a credential. Not worth building while the shared calendar exists |

### 6.4 Evidence on restraint

- NN/g, [Feature Richness and User Engagement](https://www.nngroup.com/articles/feature-richness-and-user-engagement/)
  (5 August 2007): "The more engaged users are, the more features an application can
  sustain." **Assessment:** a booking tool is used for seconds at a time, which argues
  for few features done well. The source is old and general.
- No independent study specific to small room-booking tools was found. Section 12 is
  therefore reasoned from Atrium's own constraints, not from published evidence.

## 7. Prioritised improvement opportunities

Thirteen proposals. Each is ranked on user impact, engineering value, effort, risk and
cost. **Every one remains a proposal: this document adopts none, and the roadmap's
decisions are the only record of what is approved.** FS-13 is accepted there for design
and prototyping only (D18). When the assessment was written none had been started. Since
then parts of two have been implemented on a feature branch that is **not merged and not
deployed**: four findings of FS-5, and stages A, C1 and C2 of FS-7. Their "Progress" rows
say exactly what; nothing else here has been started, and none of it is in production.
"Complexity" is implementation effort for one developer.

### Immediate improvements

Small, no architectural change. FS-1 to FS-3 need no application code at all. **FS-3
comes first**: it is listed third only because the proposal numbers were fixed before
the priorities were reviewed.

#### FS-1. Give Google Calendar a permanent sign-in

Three settings are easy to confuse, and they are separate. Facts are from Google's pages
listed in section 6.3, read on 2026-12-31.

- **User type** says who may authorise the app. *Internal* is available only to a
  project "associated with a Google Cloud Organization" and limits authorisation "to
  members of the organization". *External* is "available to any user with a Google
  Account". *Personal* limits authorisation "exclusively to the single Google Account
  that created the application".
- **Publishing status** applies to External apps. In *Testing*, only "up to 100 test
  users listed in the OAuth consent screen" may authorise, and "Authorizations by a test
  user will expire seven days from the time of consent", refresh token included. *In
  production* removes the test-user list. Google's OAuth documentation ties the
  seven-day refresh-token expiry to an External app in Testing.
- **Verification** is a review by Google and is a third thing. **Setting an app to
  "In production" does not verify it.** An app that requests a sensitive or restricted
  scope before it is verified shows an "Unverified apps warning", and is capped at
  "100 new users in total", a cap that "applies over the entire lifetime of the
  project, and it cannot be reset or changed". Verification of a sensitive scope asks
  for a privacy policy URL, a homepage "hosted on a verified domain you own", a written
  justification and a demonstration video. Google lists internal apps, apps in
  development and personal-mode apps as not needing verification.

What this means for Atrium:

- Atrium requests one scope, `calendar.events.owned`. DEPLOYMENT.md, section 11 records
  it as a **sensitive** scope. Google's public scope list does not show the category;
  the Cloud console does. **The owner should confirm the category there.**
- Exactly one Google account ever authorises Atrium: the account that owns the shared
  calendar, signed in by the owner with the local helper. No employee sees a Google
  consent screen. The 100-user cap is therefore not a practical limit, and the warning
  would be seen by the owner alone, at each sign-in.

| Route | What it needs | Verification | Warning | Expected effort |
|---|---|---|---|---|
| A. Internal | The Cloud project belongs to the organisation's Google Cloud Organization, and the calendar's account is a member of it | Not needed | None | Low, **if** such an organisation exists. Otherwise not available |
| B. External, In production, unverified | A change of publishing status in the console, on the existing project | Not done | Shown to the owner at sign-in | Low to do; **the outcome is unconfirmed** (see below) |
| C. External, In production, verified | A domain the organisation owns and can verify, a hosted privacy policy and homepage, a justification and a demonstration video, then Google's review | Done | None | Medium to high; elapsed time is Google's, not ours |
| D. Personal mode | A **new** Cloud project created by the Google account that owns the shared calendar, with a new Desktop client and a new token | Not needed | None | Low to medium: a replacement of the client and token, rehearsed first |

**Route D, Personal mode, in detail.** The roadmap records that Personal mode "is not
being pursued now" (D7, 2026-12-14). It is assessed here because it answers the weekly
expiry directly; taking it up would need that position changed by a new decision.

*What Google states* ([Get started with the Google Auth Platform](https://support.google.com/cloud/answer/15544987),
[Manage App Audience](https://support.google.com/cloud/answer/15549945),
[When is verification not needed](https://support.google.com/cloud/answer/13464323)):

- Personal-mode apps "are not subject to the OAuth user cap or 7-day test user token
  expiration", "do not require OAuth app verification", and "you will not encounter the
  unverified app warning screen when authorizing your own account".
- "Only the Google Account that created the Personal mode application can sign in or
  authorize scopes for its OAuth clients." Other accounts, "even if added as Owners or
  Editors on the same Google Cloud project, cannot authorize the app".
- "existing External or Internal applications cannot be switched to Personal".
  "Personal mode is a one-time selection when configuring a new application." The
  onboarding page creates a new project and an OAuth client in one step, and "Desktop
  app" is one of the client types offered, which is the type Atrium's helper uses.

*Can the shared calendar owner's account create and own the project?* It has to be that
account and no other. Two rules meet here: only the project's creator can authorise, and
Atrium's scope reaches only calendars the authorising account owns. So the account that
owns the shared calendar must itself create the Personal-mode project. A project created
by the developer's own account could never be authorised by the calendar's account.
Nothing in Google's pages prevents an ordinary Google account from creating such a
project, and no page read mentions a charge or a billing account. **Not confirmed
here:** which account created today's production project, whether the calendar owner's
account is a consumer or a Workspace account (Google notes that a Workspace
administrator may need to allow some services), and whether that account may create
Cloud projects at all.

*Implications of replacing the existing client and token.* The existing project cannot
be converted, so route D replaces it:

1. A new OAuth client file replaces the secret file in the host's settings, and a new
   refresh token replaces the stored one, by the existing renewal procedure
   (DEPLOYMENT section 11) run with the new client file. One redeploy. The calendar,
   its id and the three setting names stay the same.
2. Sync is interrupted only between the old token's expiry and the redeploy. Bookings
   made meanwhile wait as pending and are retried.
3. The old token and client are left alone until the new ones have run cleanly, then
   the old client is deleted so that no unused credential remains.
4. **One technical risk to rehearse.** Atrium marks each event with the booking's id in
   a *private* extended property, and after a refused duplicate create it accepts the
   existing event only if that mark is present. If Google scopes private properties to
   the client that wrote them, events written through the old client could fail that
   check after the switch and be marked `failed` for a retry. This is **not confirmed**
   in either direction and was not tested. It must be tried on the spare account and
   throwaway calendar (roadmap GC1) before production.
5. **The integration becomes tied to one account for good.** Nobody else can ever
   authorise it, so that account's password, recovery options and second factor become
   an operational dependency. If it is an individual's account, that sits badly with
   D17's aim of company ownership; if it is a role account the organisation controls,
   it fits.
6. What Google does not state: that Personal-mode refresh tokens never expire. Only the
   seven-day Testing rule is excluded. The general rules still apply, including expiry
   after six months without use, which Atrium's constant use avoids.

**Conclusion on route D:** it is the best match for how Atrium actually signs in (one
account, one calendar), it removes the expiry, the warning and verification together,
and it costs nothing. It is viable **only if** the calendar owner's account creates the
project, and it should be adopted only after the rehearsal in step 4 and a decision that
reverses "not being pursued".

| | |
|---|---|
| Problem | The OAuth app is External and in Testing, so the refresh token expires seven days after each sign-in and sync fails until the owner reconnects |
| Evidence | Roadmap sections 7.2 and 13 (D7, D17); DEPLOYMENT sections 11 and 13; Google's documentation (section 6.3) |
| Why it matters | The integration is unreliable by design, and its reliability depends on one person's calendar reminder |
| Proposal | Decide ownership (D17), then choose a route in this order of preference: **A** if the organisation has a Google Cloud Organization; otherwise **D** if the calendar owner's account can create the project and the rehearsal passes; otherwise **B**, tested before it is relied on; **C** last. The route itself is D7 |
| Benefit | Removes a weekly manual task and the most likely cause of sync failure |
| Complexity | **Low to medium, and not known until the route is chosen.** Route A or B is a console change plus one sign-in. Route D is a new project, client and token, a rehearsal and one redeploy. Route C is a small project of its own |
| Dependencies and risks | (1) Supervisor decision on ownership. (2) Whether the organisation has a Google Cloud Organization at all: unknown here. (3) **Route B is unconfirmed:** Google's pages state the seven-day expiry for Testing and do not state what an unverified app In production receives, so B must be proven by observation, not assumed. (4) **Route D** needs the calendar owner's account to create the project, a changed decision on Personal mode, and the rehearsal of the private-property question above; it ties the integration to that one account. (5) Any route that changes the signing-in account means a new shared calendar, and the events already written stay in the old one (inferred from the scope's description; it touches D8). Route D does not change the account. (6) Route C needs a public privacy policy and a verified domain; whether the organisation has them is unknown |
| Zero-cost approach | Routes A, B and D are console settings and cost nothing; no page read mentions a charge or a billing account for Personal mode, and none is to be linked. Route C is free **only if** the organisation already has a domain and somewhere to host two pages; Google's pages state no fee for sensitive-scope verification, and none was confirmed |
| Success | Sync still reports `ok` on day 8 and day 14 after a sign-in, with no renewal in between |
| Decision needed | **Yes: supervisor (D7, D17).** Route D also needs the 2026-12-14 position on Personal mode changed |

#### FS-2. A backup and one rehearsed restore

The database host offers several different things, and only one of them is
time-limited. Facts are from the host's documentation listed in section 6.3, read on
2026-12-31.

| Mechanism | What it is | On the free plan | State recorded for Atrium |
|---|---|---|---|
| Point-in-time restore ("history window") | Rolls the production branch back to any moment inside the window. Change records "that fall outside the configured history window are automatically removed" | 6 hours, "capped at 1 GB of history" | Available, and the only mechanism in use |
| Manual snapshot | "Snapshots capture the state of your branch at a point in time". "Manual snapshots never expire unless you give them an expiration" | A count limit of "1 manual snapshot". **Not confirmed to be free: see below** | None recorded. **Not recommended** |
| Branch | A copy-on-write clone that persists until deleted; up to 10 per project | Available | `backup-before-0012` exists at revision 0004 and predates everything written since |
| Independent backup (`pg_dump`) | A file held outside the host. The host documents it and says to use "an unpooled connection string" | Not a plan feature; always possible | None recorded |

So the accurate statement is narrower than "nothing older than six hours can be
recovered". **Point-in-time restore reaches back six hours.** Beyond that, production can
be recovered only to a moment at which a snapshot, a branch or a dump was taken. The
records show no such copy more recent than the pre-migration branch, so today a mistake
noticed after six hours could be undone only by returning to a state that predates the
current data. That is a gap in practice, not a limit of the platform.

**Can a manual snapshot generate a charge on the free plan? Conclusion: it is not
confirmed to be free, so none is to be created.** The host's pages disagree with
themselves on the point ([pricing](https://neon.com/pricing) and
[plans](https://neon.com/docs/introduction/plans), both updated 2026-12-23;
[backup and restore](https://neon.com/docs/guides/backup-restore), updated 2026-12-18):

- The plan table's Free column says "1 manual snapshot" and shows no price; the paid
  columns say "100 manual snapshots, $0.09/GB-month".
- The same pages state without naming a plan: "Snapshot storage is billed at
  $0.09/GB-month."
- The pricing page adds: "Snapshots are billed at $0.09/GB-month for both manual and
  scheduled storage. The table figures are per-project count limits, not free
  allowances."
- The same pages say the Free plan "is permanent (not a trial); no credit card
  required" and that "On the Free plan, there is no monthly cost". No page read says
  that a Free-plan snapshot is free, and none says that it is charged.

Read strictly, "1 manual snapshot" is a limit on how many may exist, not a promise that
its storage costs nothing. A project with no payment card on file probably cannot be
billed at all, but that is an inference and not something the host states. Under this
project's rule that spending is zero without exception, an inference is not enough.
**A manual snapshot is therefore not part of this proposal.** It could be reconsidered
only on a written statement from the host that snapshot storage on the Free plan is not
charged, and that is the owner's to obtain; nothing here asks for it to be tried.

| | |
|---|---|
| Problem | No copy of production newer than the pre-migration branch is recorded, no backup is scheduled, and no restore has ever been rehearsed |
| Evidence | Runbook "Operational gaps"; DEPLOYMENT section 13; section 6.3. **The current state of snapshots and branches needs owner verification** |
| Why it matters | Bookings and the audit trail are the organisation's record. A restore that has never been rehearsed is not known to work |
| Proposal | An owner-run `pg_dump` over a direct connection, encrypted, kept in secure storage the organisation already controls, on a regular day and before any risky operation. Then one restore rehearsed into a local database. All of it written as a reviewed procedure in DEPLOYMENT.md. **No snapshot is created** |
| Benefit | Recovery no longer depends on noticing a problem within six hours, and the restore is known to work |
| Complexity | Low. A procedure, not a feature |
| Dependencies and risks | **The proposal depends on secure, organisation-controlled storage already existing** (see the next row). The dump contains names, email addresses and password hashes, so who can read it is a decision. Production access is owner-only (roadmap rule 6). A scheduled GitHub workflow could run the dump for nothing, but it would put the database address in the secrets of a public repository and stops silently after 60 days without activity; it is not recommended |
| Zero-cost approach | `pg_dump` is part of PostgreSQL, encryption uses a tool the organisation already has, and the rehearsal uses a local database. **It is free only if suitable storage already exists.** No storage, subscription or service is to be bought or signed up for, and no snapshot is to be created. If no such storage exists, nothing is built: the remaining risk is recorded and the question goes to the supervisor. An individual's personal device or personal cloud account is not organisation-controlled storage |
| Success | A dated restore rehearsal is recorded, with row counts matching the source; the procedure names where the copy is kept and who can read it; nothing was spent |
| Decision needed | **Yes: owner (procedure); supervisor (where a copy may be kept, and what to accept if no storage exists)** |

#### FS-3. Verify two production settings that decide who can sign in

**This is the first thing to do in this plan.** It is a check of two existing settings by
the owner, not development work, and it comes before any feature. Both risks below are
**unverified**: the repository cannot show what production is set to, and nothing in
production was inspected for this document. Each stays marked unverified until the owner
has checked and recorded the result.

| | |
|---|---|
| Problem | (a) **Availability.** If no client-address setting is configured, sign-in throttling may count the whole office, and everyone else, as one address. (b) **Confidentiality.** Registration was last recorded as on; if no email-domain list is set, anyone who can receive email can create an account |
| Evidence | `backend/app/auth/throttle.py:97-99` (the fallback is the connecting peer, which behind the host is its proxy); `render.yaml` sets neither `CLIENT_IP_HEADER` nor `TRUSTED_PROXIES`; roadmap section 9 ("Client IP header checks: Not verified") and D15; `backend/app/config.py:236` (the domain list defaults to none) |
| Why it matters | (a) The address limit is checked before the password. If it is shared, 50 failed attempts in 15 minutes by anyone, from anywhere, would refuse sign-in to every employee for the rest of the window, and could be repeated; registration requests would share one limit of 10. (b) An account, once created, can read every booking's title, time and booker's name, and can make bookings |
| Severity if confirmed | (a) High: anyone on the internet could keep the office locked out. (b) High: internal information open to anyone. **Neither is confirmed** |
| Proposal | The owner (1) reads whether registration is on from the public endpoint, (2) checks the domain list and the two client-address settings in the hosting dashboard, (3) completes the verification in DEPLOYMENT section 3 before setting any header, and (4) records each result, dated, in the roadmap. Optionally, a later code change logs at start-up which address mode is in use |
| Benefit | Turns two unknowns with serious consequences into recorded facts, and fixes them if they are real |
| Complexity | Low. No application code |
| Dependencies and risks | Owner access to the hosting dashboard. A wrongly set address header lets a client choose its own address, which is why DEPLOYMENT section 3 requires verification first. Turning registration off or narrowing the domain list is also an onboarding decision (D15) |
| Zero-cost approach | Configuration only |
| Success | Both settings recorded with a date and marked verified; D15 decided or re-confirmed as temporary |
| Decision needed | **Yes: owner, now; supervisor for the onboarding policy (D15)** |

#### FS-4. Switch on the free repository safety net

| | |
|---|---|
| Problem | Nothing watches dependencies or secrets, CI does not run the linter the project uses, and the production image is never built before a deploy |
| Evidence | No `.github/dependabot.yml`; `.github/workflows/ci.yml` has no Ruff, image-build or audit step; `uvloop` absent from `backend/constraints.txt` although `uvicorn[standard]` is a dependency |
| Why it matters | A public repository with a hand-deployed image has no early warning of a vulnerable dependency or a broken build |
| Proposal | Weekly Dependabot for pip, npm and GitHub Actions; GitHub code scanning, secret scanning and push protection; `ruff check` and a `docker build` job in CI; pin `uvloop` |
| Benefit | Continuous, free review that costs no developer time until it finds something |
| Complexity | Low |
| Dependencies and risks | Dependabot pull requests need someone to read them; group them weekly to keep the volume down. The backend constraints file is a manual freeze, so Python updates need the freeze regenerated |
| Zero-cost approach | All of these are free for public repositories (section 6.3). No account, card or new service |
| Success | CI fails on a lint error and on an image that does not build; the first dependency pull requests arrive |
| Decision needed | Owner approval only (repository settings and a CI change) |

#### FS-5. A batch of small UX corrections

| | |
|---|---|
| Problem | Section 3.1, findings U3, U4, U6, U7, U8, U9, U10, U11, U13, U14 and the wording in U2 |
| Evidence | File and line for each in section 3.1 |
| Why it matters | These are what employees touch every day: a blanking screen, a misleading error, a silent failed submit |
| Proposal | One frontend change set, in this order: stop hiding the app on focus return (U3); correct timeout messages and retry timed-out reads (U4); focus and announce errors in every form (U6); show the calendar outcome and fix the toast in Admin (U7, U11); the remaining small items |
| Benefit | The largest improvement in perceived quality per day of work in this plan |
| Complexity | Low to medium; frontend only apart from U9, which adds one field to a response |
| Dependencies and risks | Must keep the `fb26e15` booking-dialog safety behaviour and its tests (roadmap rule 17). U3 touches session isolation, which is security-relevant: the identity check must stay |
| Zero-cost approach | Existing stack; no new dependency |
| Success | Returning to the tab no longer shows "Loading…" when the same person is signed in; a failed submit moves focus to the error; existing tests still pass and new ones cover each fix |
| Decision needed | Owner approval only |
| Progress (2026-12-31, feature branch `43a7e51`, not merged or deployed) | **Done on the branch:** U4, U6, U7 and U11. **U3 was attempted, then reverted and deferred:** its marker in browser storage could let a newer tab keep showing the previous employee's page when an older tab had changed the session. A future U3 must keep identities apart across tabs, older bundles included, and never show cached private information while the identity is uncertain. **Not started:** U8, U9, U10, U13, U14 and the wording in U2. Not checked in a real browser |

### Next development phase

Each deserves a planned cycle with its own design and review.

#### FS-6. Account lifecycle: recover, change, deactivate

| | |
|---|---|
| Problem | No password reset or change, no way for an administrator to deactivate or reactivate an account, and the interface tells users to ask for something impossible |
| Evidence | `backend/app/api/auth.py` has only login, logout and me; `LoginPage.tsx:102`; roadmap D4, D6; runbook gaps |
| Why it matters | The first forgotten password in production has no reviewed remedy. Offboarding a leaver needs direct database access |
| Proposal | (1) Self-service reset by emailed link, reusing the registration token machinery with a separate purpose, single-use, ending all sessions. (2) Change password while signed in, ending other sessions. (3) An administrator list of employees with audited deactivate and reactivate (the session-ending trigger already exists). Role grants stay outside the app |
| Benefit | Removes the two most likely support requests and two runbook gaps |
| Complexity | Medium |
| Dependencies and risks | Reset is the most attacked flow in any system: uniform answers, throttling, short-lived single-use links, and no account enumeration are required. Needs registration's mail settings in production. May need a migration (so FS-10 first if it does) |
| Zero-cost approach | Existing mail provider and token code; volume is a few emails a month |
| Success | A user recovers an account without the owner; an administrator deactivates a leaver and the audit trail shows it; the runbook's two gaps are closed |
| Decision needed | **Yes: owner and supervisor (D4 scope, D6 procedure)** |

#### FS-7. Make calendar sync operable by an administrator

| | |
|---|---|
| Problem | Health is permanently `degraded` after one old failure; token failures turn into per-booking failures; administrators can neither see nor retry failed syncs |
| Evidence | A1, A2, A3, A4, A5 in section 4.2; roadmap D9 |
| Why it matters | After any outage, recovery depends on every affected employee noticing and pressing "Try again" |
| Proposal | Bound the health count to bookings that have not ended; do not spend attempts on token-refresh failures; show sync state and a filter in Admin → All bookings; one audited "retry failed" action; shorten the inline wait; make the worker poll slowly when idle |
| Benefit | Health becomes a real signal; an outage is recovered by one person in one click |
| Complexity | Medium |
| Dependencies and risks | Changes the most intricate module (`calendar_sync.py`, 830 lines, with the largest share of the backend tests). Each change is small and independently testable; they should land separately |
| Zero-cost approach | Existing stack |
| Success | With one old failed row present, health reports `ok`; after a simulated token expiry and renewal, pending rows recover with no user action |
| Decision needed | **Yes: owner (D9)** |
| Progress (2026-12-31, feature branch `43a7e51`, not merged or deployed) | See "FS-7 progress" below |

**FS-7 progress.** The work was split into stages, each its own commit. On the feature
branch only; production is unchanged.

| Stage | Status | What exists |
|---|---|---|
| A. Visibility and filter | **Done on the branch** (`8435c55`) | Admin → All bookings marks a booking whose event is still updating or has failed, telling "not in the calendar" from "not removed"; `GET /admin/bookings` takes `calendar_sync=pending\|failed`, applied before paging. No migration |
| C1. Health accuracy (A1) | **Done on the branch** (`49745c1`) | A failed row counts against health only while its booking has not ended |
| C2. Refused credentials (A2) | **Done on the branch** (`43a7e51`) | A refusal by Google's token endpoint leaves the row pending, uses no attempt, retries after the longest delay, and makes health `degraded` until a sync succeeds |
| B. Administrator retry (A3) | **Not implemented** | No retry endpoint, no migration `0013`, no new audit action, no bulk retry. The audit table accepts only its existing actions, so an audited retry needs a migration and therefore FS-10. Needs D9 |
| D. Idle-aware worker (A4) | **Not implemented** | Polling is unchanged |
| Shorter inline wait (A5) | **Not implemented** | The request still waits as before for its own attempt |

Both success criteria above are met in the branch's local tests, with Google replaced by
a fake; neither has been observed against the real service or in production. C2 has
limits that the roadmap's section 12.5 lists in full: its signal lives in the process's
memory, so it is unknown after a restart until the next attempt and would be separate
in each process; a success with a cached access token does not prove the refresh token
is healthy; a refusal met only during a presence check does not set it; a `401` from
the Calendar API itself still uses attempts; and rows stay pending through a long
outage, even for bookings that have ended. It does not replace FS-1.

#### FS-8. Change a booking without cancelling it

| | |
|---|---|
| Problem | Any correction is a cancellation and a new booking |
| Evidence | U1; roadmap B7, section 11.1 (workstream H), D3 |
| Why it matters | The most common real-world need after booking. Today it risks losing the slot and pollutes history |
| Proposal | Run workstream H's design phase with a deliberately narrow first scope: the booker may change title, description and attendee count, and move the time **within the same room**, for a booking that has not started. Room moves, administrator edits and Quick Extend come later or never |
| Benefit | Covers most corrections with a fraction of workstream H's complexity: one room lock, no deadlock ordering, the exclusion constraint unchanged |
| Complexity | Medium to high. Needs a calendar event-update path, which G1.5 does not have |
| Dependencies and risks | D3. The roadmap's engineering considerations in section 11.1 apply in full. Where change history is kept must be decided. Must keep the booking dialog's safety behaviour |
| Zero-cost approach | Existing stack |
| Success | A time change keeps the booking id and the calendar event id; a conflicting change answers `409` and leaves the booking untouched |
| Decision needed | **Yes: owner (D3), after the design phase** |

Paired with this, and needing its own decision: **tell the booker when the office
cancels their booking** (UX audit F01, recorded as needing a product decision). Today
they find out only by opening the app. One transactional email per administrative
cancellation is low volume and fits the mail allowance.

#### FS-9. Confirm the booking rules and show them in the form

| | |
|---|---|
| Problem | Office hours, working days, maximum length and advance limit are unset in production, so a booking at 03:00 or in the year 9999 is accepted; when they are set, the form will not know them |
| Evidence | `render.yaml` sets none of them; DEPLOYMENT section 10; U5; roadmap B4, D5 |
| Why it matters | The schedule currently permits bookings nobody intends; fixing that without telling the form creates refused submissions |
| Proposal | Decide the rules (D5) and set them. Then expose them to signed-in employees and cap the form's date and end-time options |
| Benefit | The form never offers what the server will refuse |
| Complexity | Low (settings) plus low to medium (one read-only field and form limits) |
| Dependencies and risks | D5. Existing bookings outside new rules are unaffected; that should be stated when the rules are set |
| Zero-cost approach | Existing stack |
| Success | With rules set, no option the form offers is refused for a policy reason |
| Decision needed | **Yes: supervisor (D5)** |

#### FS-10. A repeatable path for the next migration

| | |
|---|---|
| Problem | The only reviewed production migration helper goes from 0004 to 0012. Nothing checks at start-up that the schema matches the code |
| Evidence | A6; runbook gaps ("Applying migrations after 0012"); DEPLOYMENT section 5 |
| Why it matters | FS-6 and FS-8 may each need a migration. Without this, each becomes a one-off review of a new script |
| Proposal | One parametrised helper ("from the current revision to head") that keeps the typed confirmation, backup branch and verification steps; a start-up check of the schema revision, reported by `/health` |
| Benefit | Schema changes become routine instead of events |
| Complexity | Medium |
| Dependencies and risks | Production runs remain owner-only and rehearsed on a branch first. Migrations 0001 to 0012 are never modified (roadmap rule 7) |
| Zero-cost approach | Existing tooling |
| Success | A rehearsal migrates a branch at 0012 to a new revision with the helper and verifies; `/health` reports a mismatch when one is introduced deliberately in a test |
| Decision needed | **Yes: owner (procedure review)** |

#### FS-11. A few real-browser checks

| | |
|---|---|
| Problem | Every frontend test runs in jsdom against an in-memory fake. The layout code, focus behaviour and touch targets, which are the least testable parts, are covered only by class-name assertions. No test drives a real browser against the real backend |
| Evidence | [ARCHITECTURE.md](ARCHITECTURE.md#how-behaviour-is-verified); `frontend/src/test/`; A9 |
| Why it matters | The schedule's layout is where regressions will come from, and it is where the tests cannot see |
| Proposal | A small Playwright suite in CI: sign in, book, conflict, cancel, on a desktop and a phone viewport, with an automated accessibility scan on each screen |
| Benefit | Catches what jsdom cannot; a scan finds a documented share of WCAG issues automatically |
| Complexity | Medium |
| Dependencies and risks | Two new development dependencies, which roadmap rule 16 requires justifying: nothing already in the project can run a real browser. Keep the suite under a dozen tests so it stays fast and trusted |
| Zero-cost approach | Playwright and axe-core are open source and run on free hosted runners (section 10) |
| Success | The suite runs in CI in a few minutes and fails when a deliberate layout or accessibility regression is introduced |
| Decision needed | Owner approval (new development dependencies) |

### Longer-term direction

#### FS-12. Recurring bookings, if real use asks for them

| | |
|---|---|
| Problem | A weekly meeting must be booked once per week by hand |
| Evidence | Roadmap section 11 lists recurring bookings as **Out of scope** (V2_SPEC B.7). Both comparable open-source products treat repetition as core (section 6.1) |
| Why it matters | It is the one capability comparable tools have that a growing number of Atrium's users would plausibly miss |
| Proposal | **Not now.** Revisit only after FS-8 exists, and only if the data shows it: for example, the same employee booking the same room at the same weekday and time four weeks running. If approved, store a simple rule (weekly, until a date), create ordinary booking rows up to a bounded horizon, and report which instances conflicted |
| Benefit | Removes repetitive work for standing meetings |
| Complexity | High: series edits and cancellations, partial conflicts, the calendar sync for each instance |
| Dependencies and risks | Needs a new owner decision to move it out of "Out of scope". Depends on FS-8 and FS-10. A recurring series can monopolise a room, so it needs the advance limit from FS-9 |
| Zero-cost approach | Existing stack; no library needed for a weekly rule |
| Success | Defined in its own design phase |
| Decision needed | **Yes: owner; currently out of scope** |

#### FS-13. Personalise Atrium's appearance

Added 2026-12-31 after the assessment, at the owner's direction. It does not come from a
finding in sections 3 to 5: the assessment found the present identity coherent and
accessible (section 3.3), and that stands. It is recorded here as a **design-first**
proposal. The owner accepted it for design and prototyping only (roadmap D18,
workstream I, section 11.2 there). It is not scheduled and not approved for
implementation.

| | |
|---|---|
| Problem | Everyone sees the same appearance. There is no dark mode and no way for a person to make the tool feel like their own workspace |
| Evidence | Owner's direction, 2026-12-31. In the code, every colour is a token in `frontend/src/index.css` and components use semantic token names only (roadmap section 4.4), which is what makes a set of alternative values possible without touching components. No user research or usage data supports it yet |
| Why it matters | Atrium is meant to become a design-led product; a tool used every day is one people like to make their own. A dark mode is also a comfort and accessibility matter for some people |
| Proposal | **Design and prototype first; build nothing yet.** Explore: curated theme presets and palettes; a person's own accent colour or palette; light, dark and system-following modes; supported adjustments such as typography or density where useful; an immediate preview and a clear reset to the default; and whether the preference stays on one device or is saved to the account. Clay & Linen stays the default, and the choice is per person, never global |
| Benefit | A product people enjoy using, with a dark mode, without changing how anything works |
| Complexity | Design: medium. Implementation, if ever approved: medium for device-only presets and modes; higher if saved to the account (a stored preference, an API change and a migration) or if a free colour choice must be held to contrast rules |
| Dependencies and risks | Every preset and every permitted colour must keep the documented contrast ratios; status, warning, danger, focus and disabled states must stay clear without relying on colour. The booking grid's states need their own dark treatment. Saving to the account depends on FS-10. Keeping it on the device must be weighed against the session design's rule that nothing about a signed-in person is kept in browser storage. Risk of scope growth: no arbitrary CSS, no layout customisation |
| Zero-cost approach | The existing design tokens and CSS custom properties; the browser's own `prefers-color-scheme`. No library, no paid themes, no marketplace, no subscription, no external service |
| Success | Defined in its design phase. At the least: a reviewed design and prototype; every offered appearance meets the contrast ratios; a person who chooses nothing sees today's Atrium unchanged |
| Decision needed | **Yes: owner (D18).** Accepted for design and prototyping; implementation needs a separate approval after the design is reviewed |

Other longer-term candidates, each already recorded in roadmap section 11 and left
where it is: single sign-on (only if the organisation adopts an identity provider); a
combined calendar endpoint (only if measurements show the per-room requests hurt);
database role separation (D10, already proposed there).

### Ranking

| Rank | Proposal | User impact | Engineering value | Effort | Risk | Additional cost |
|---|---|---|---|---|---|---|
| 1 | FS-3 Verify sign-in settings | High if wrong (unverified) | High | Low | Low | 0 |
| 2 | FS-1 Permanent Google sign-in | High | High | Low to medium | Medium (route B unconfirmed) | 0, conditional |
| 3 | FS-2 Backup and restore | High if needed | High | Low | Low | 0, conditional |
| 4 | FS-6 Account lifecycle | High | High | Medium | Medium | 0, conditional |
| 5 | FS-5 UX corrections | High | Medium | Low-medium | Low | 0 |
| 6 | FS-7 Sync operability | Medium | High | Medium | Medium | 0 |
| 7 | FS-8 Booking changes | High | Medium | Medium-high | Medium | 0, conditional |
| 8 | FS-4 Repository safety net | Low | High | Low | Low | 0, conditional |
| 9 | FS-9 Booking rules in the form | Medium | Medium | Low-medium | Low | 0 |
| 10 | FS-10 Migration path | None directly | High | Medium | Medium | 0 |
| 11 | FS-11 Real-browser checks | None directly | Medium | Medium | Low | 0, conditional |
| 12 | FS-12 Recurring bookings | Medium | Low | High | High | 0 |
| 13 | FS-13 Personalised appearance (design first) | Medium | Low | Medium; higher if saved to the account | Low to medium (accessibility, scope growth) | 0 |

FS-3 ranks first because it is the cheapest item here and guards against the two most
serious consequences, a lock-out of every employee and open registration. Both are
unverified, which is the reason to check them before anything else. "Conditional" costs
are explained in section 10. FS-13 ranks last because it answers no finding and removes
no risk; its rank says nothing about how much it is wanted, and its design work can run
whenever the owner chooses because it touches no code.

The order to **do** them differs from the rank because of dependencies: section 9.

## 8. Proposed product direction

### 8.1 The direction in one sentence

Atrium should stay a small, dependable room-booking tool for one office, and its next
phase should make it **run without its developer** before it gains any new capability.

### 8.2 What that means in practice

1. **Remove the single point of failure.** Today the owner renews a token weekly, is
   the only person who can reset a password, and holds no rehearsed way to restore the data. FS-1, FS-2 and
   FS-6 each remove one of those.
2. **Make trouble visible to the people who can act on it.** An Office Administrator
   should be able to see that calendar sync has failed and fix it (FS-7), without logs.
3. **Finish the two lifecycles.** A booking should be changeable (FS-8). An account
   should be recoverable and removable (FS-6).
4. **Polish what is used daily** (FS-5), not what is used monthly.
5. **Grow in one direction only when use demands it** (FS-12).

Separately from these five, the owner has set a design direction: Atrium should become a
design-led product in which each person can choose their own appearance (FS-13). It adds
no capability and is a design project first, so it does not compete with the order
above, and it must not delay items 1 to 3.

### 8.3 Measure before building

Atrium already records everything needed to decide later questions without guessing.
Before any proposal about no-shows, quotas or recurrence, a read-only query on existing
data can answer: how often is a booking cancelled within an hour of its start; how
often does the same person book the same room at the same weekly time; how full are the
rooms at peak. Those numbers, from this office, are better evidence than any vendor
statistic in section 6.1.

## 9. Practical implementation roadmap

Sized for one developer working part-time. No dates are proposed; the phases are
ordered by dependency. **Nothing here is scheduled or approved.** It complements the
roadmap's section 14 and does not replace it: FS-6 and the D10 work are the roadmap's
existing "Phase 6", and FS-8 is its "Phase 7" item.

### Stage A: decisions and safety (no application code)

**FS-3 first**, as an owner verification task that waits for nothing. Then FS-1 and
FS-2. All three depend only on the owner and supervisor and are independent of each
other. No feature work in stages D or E should start while FS-3 is unverified.

### Stage B: independent engineering (can run in parallel with stage A)

FS-4, then FS-5. Neither needs a decision beyond approval, a migration or production
access.

### Stage C: foundations for features

FS-10 (migration path), then FS-7 (sync operability). FS-11 fits here if capacity
allows; it protects stages D and E.

### Stage D: account lifecycle

FS-6, after D4 and D6 are decided, and after FS-10 if it needs a migration.

### Stage E: booking lifecycle

FS-9 (after D5), then the design phase and implementation of FS-8 (after D3).

### Postponed

FS-12 and every item in the roadmap's section 11 not named above.

### Design only, unscheduled

FS-13. Its design and prototyping need no code change and can run beside any stage when
the owner chooses. It has no place in the build order until the design has been reviewed
and the owner approves implementation (D18); if it then needs a stored preference, it
follows FS-10.

### Progress against these stages (2026-12-31)

On the feature branch `43a7e51`, not merged or deployed: part of stage B (FS-5's U4, U6,
U7 and U11) and part of stage C (FS-7's stages A, C1 and C2). FS-4 and FS-10 have not
been started, so FS-7's administrator retry, which needs a migration, has not either.
Stage A of this roadmap (FS-3, FS-1, FS-2) is the owner's and is not recorded as done.

### Fix before adding features

A1 and A2 (sync health and token handling), U3 and U4 (focus-return blanking and
timeout messages), and G1 to G3. A new feature built on a sync that reports `degraded`
for ever, or on a service with no backup, inherits those weaknesses.

### Outlines and acceptance criteria for the highest-priority proposals

**FS-3. Verify the sign-in settings** (first)

1. Owner requests `GET /api/v1/auth/registration` and records whether it is on.
2. Owner reads, in the hosting dashboard, whether `REGISTRATION_EMAIL_DOMAINS`,
   `CLIENT_IP_HEADER` and `TRUSTED_PROXIES` are set. Values are not copied anywhere.
3. If no client-address setting is in place, owner follows DEPLOYMENT section 3 and
   verifies the header before setting it.
4. If registration is on without a domain list, owner sets the list or turns
   registration off, and the supervisor decides D15.
5. Roadmap sections 9 and 13 record each result with its date.

Acceptance: both items are recorded as verified, with a date; a failed sign-in from one
network does not count against another; an address outside the allowed domains is
refused at registration, or registration answers that it is off.

**FS-1. Permanent Google sign-in**

1. Supervisor decides which account owns the Cloud project, OAuth client and calendar
   (D17).
2. Owner establishes whether the organisation has a Google Cloud Organization, and
   reads the scope's category in the Cloud console.
3. Owner establishes which Google account owns the shared calendar, whether it may
   create a Cloud project, and which account created the current one.
4. A route is chosen (D7): A if Internal is possible; otherwise D if the calendar
   owner's account can create the project; otherwise B.
5. **For route D, a rehearsal first** on the spare account and throwaway calendar: a
   Personal-mode project, an event written through an old client, then the duplicate
   and deletion checks through the new one.
6. Owner applies the route and signs in once with the existing helper.
7. **For route B, a two-week observation before it is relied on.** If sync stops again
   after seven days, B has failed and the choice returns to the supervisor with route C.
8. Roadmap D7 and D17, and DEPLOYMENT sections 11 and 13, are updated.

Acceptance: health reports `calendar_sync: ok` on day 8 and day 14 after the sign-in
with no renewal; the weekly row is removed from the routine checklist only after that
observation; no billing account is linked to the project.

**FS-2. Backup and restore**

1. Owner records what exists today on the host, by reading only: branches, and any
   snapshot already there. No snapshot is created.
2. Supervisor confirms whether secure, organisation-controlled storage already exists
   for an encrypted dump, and who may read it. If none exists, the proposal stops here
   and the remaining risk is recorded.
3. A reviewed procedure is added to DEPLOYMENT.md: `pg_dump` over a direct, not pooled,
   connection, encrypted, to that storage.
4. One restore is rehearsed into a local database; row counts are compared.
5. The runbook's backup gap is updated to point at the procedure.

Acceptance: a dated rehearsal record exists; the restored copy has the same row counts
per table and passes a sign-in and a schedule read locally; no secret or dump is in the
repository; nothing was purchased or signed up for.

**FS-6. Account lifecycle**

1. D4 and D6 decided: self-service reset by email, and which employee actions
   administrators get.
2. Design note: token purpose and binding, throttles, wording, audit entries.
3. Backend: request-reset and complete-reset endpoints mirroring registration's
   uniform answers; change-password; admin list, deactivate, reactivate.
4. Frontend: "Forgot your password?" flow; an Employees view in Admin; corrected
   sign-in wording.
5. Tests in the style of the existing registration and admin suites.

Acceptance: the same answer for known and unknown addresses; a link works once and for
30 minutes; a completed reset ends every session of that account; deactivation ends
sessions at once and writes one audit row; no route can grant a role; an employee
cannot deactivate anyone.

**FS-5. UX corrections**

1. U3: pages stay visible during the focus re-check; they are replaced only when the
   employee id changes.
2. U4: separate messages for timed-out reads and writes; timed-out reads retry.
3. U6: every form focuses its first invalid field or error; errors are announced.
4. U7, U11: Admin shows the calendar outcome, keeps its live region mounted, and
   prevents closing a dialog while saving.
5. U8, U9, U10, U13, U14 and the wording in U2.

Acceptance: each item has a test that fails before and passes after; the existing
booking-dialog safety tests are unchanged and pass; a keyboard-only pass through
sign-in, booking and cancelling reaches every error message.

**FS-7. Sync operability**

1. Health counts only failures for bookings that have not ended.
2. Token-refresh failures do not consume attempts.
3. Admin → All bookings shows sync state with a "failed" filter.
4. An audited "retry failed" action for administrators.
5. Shorter inline wait; idle-aware polling.

Acceptance: with one failed row for an ended booking, health is `ok`; after a
simulated token expiry and renewal, pending rows recover with no user action; an
administrator's bulk retry writes one audit row and requeues only failed rows; an
employee calling the endpoint gets `403`.

## 10. Free technology and tooling recommendations

Preference order used: what Atrium already has; what the browser or platform provides;
open-source libraries; free GitHub features. **No account was created and nothing was
enabled for this assessment.**

### Cost conditions

Zero additional cost is a requirement. Seven proposals meet it with nothing left to
confirm: **FS-3, FS-5, FS-7, FS-9, FS-10, FS-12 and FS-13** use only the existing code,
settings and tools. The other six are free **on a condition that is not yet confirmed**.
If a condition fails, the proposal is reduced or stops as the last column says; it is
never rescued by paying.

| Proposal | Free on the condition that | If the condition does not hold |
|---|---|---|
| FS-1 | Route A, B or D works. All three are console settings; no page read mentions a charge or a billing account for Personal mode. Route C is free only if the organisation already owns a domain it can verify and can host a privacy policy and homepage; Google's pages state no verification fee, and none was confirmed. No billing account is linked to the Cloud project | Stay on the weekly renewal and return the choice to the supervisor |
| FS-2 | Secure storage that the organisation already controls is available for an encrypted dump. **A manual snapshot on the database host is excluded:** whether it is charged on the Free plan is not confirmed either way | Build nothing and record the remaining risk. Buy no storage and create no snapshot |
| FS-4 | The repository stays **public**. Free hosted runners and free code scanning, secret scanning and push protection are stated for public repositories (section 6.3). PR #8 asks the supervisor whether `DEPLOYMENT.md` should stay public | If the repository is made private, re-check each feature's terms first. Dependabot is on all plans; the scanning features may not be |
| FS-6 | Production email is already configured, and reset emails stay inside the mail provider's free daily allowance. The 300-a-day figure is from search results only | Confirm the allowance before building. If it cannot be met, password reset becomes an administrator action in the app instead of an email |
| FS-8 | Only for its optional email on an office cancellation: the same mail allowance as FS-6. Changing a booking itself has no condition | Leave the email out |
| FS-11 | The repository stays public, as for FS-4. Its two tools are open source | Run the checks on a developer machine instead of CI |


### Recommended

| Tool | Purpose | Licence | Cost and billing risk | Used by |
|---|---|---|---|---|
| Dependabot | Dependency alerts and update pull requests | GitHub feature | Free on all plans; cannot bill | FS-4 |
| GitHub code scanning, secret scanning, push protection | Static analysis and leaked-secret detection | GitHub feature | Free for public repositories; cannot bill | FS-4 |
| Ruff (already a development dependency) | Lint in CI | MIT | None | FS-4 |
| `pg_dump` | Backups | PostgreSQL licence | None | FS-2 |
| [Playwright](https://playwright.dev/docs/accessibility-testing) | Real-browser tests | Apache-2.0 (from memory; confirm in the repository) | None; runs on free hosted runners for a public repository | FS-11 |
| [axe-core](https://github.com/dequelabs/axe-core) with `@axe-core/playwright` | Automated accessibility scan | MPL-2.0 | None. The project states it finds "on average 57% of WCAG issues automatically", so it supplements manual checks | FS-11 |
| [pip-audit](https://pypi.org/project/pip-audit/) | Python vulnerability audit in CI | Apache-2.0 | None | FS-4, optional beside Dependabot |

### Optional, only with a reason

| Tool | Note |
|---|---|
| [Hypothesis](https://pypi.org/project/hypothesis/) (MPL-2.0) | Property tests for overlap and time rules. Useful if FS-8 or FS-12 goes ahead |
| [eslint-plugin-jsx-a11y](https://github.com/jsx-eslint/eslint-plugin-jsx-a11y) (MIT) | Static accessibility lint. Cheap, but the code already follows these rules by hand |
| A web app manifest and icons | Lets a phone user add Atrium to the home screen. A few hours; no service worker and no offline mode |

### Considered and not recommended

| Tool or service | Reason |
|---|---|
| Uptime monitors and keep-alive pingers (UptimeRobot, Better Stack, cron-job.org) | Forbidden by the project's own rule (DEPLOYMENT section 8). They would spend the 750-hour allowance, and with the current worker would also keep the database awake beyond its allowance. Some free tiers are worded for personal use |
| Hosted error tracking (Sentry, hosted GlitchTip) | A new external service receiving application data, with free quotas whose over-limit behaviour was not confirmed. Self-hosting needs an always-on server, which is not free here |
| FullCalendar | The free plugins are MIT, but the premium scheduler is commercial or AGPLv3 ([fullcalendar.io/license](https://fullcalendar.io/license)), and the resource views a room grid needs are believed to be premium (not confirmed). Atrium's own grid already works and is more accessible |
| react-big-calendar, date-fns, a Temporal polyfill | Nothing they do is missing. The frontend has four runtime dependencies and handles one fixed-offset zone with `Intl` |
| Web push notifications | On iOS they need the app added to the Home Screen first ([WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/), 16 February 2023). High effort for a notification the shared calendar already provides |
| Google Calendar push channels and two-way sync | Channels must be renewed by hand and "are not 100% reliable" (Google's push guide), and a webhook would hit a sleeping service |
| A paid host, cron service or worker | Outside the zero-cost rule; D16 already records one such investigation as not approved |

## 11. Risks, dependencies and decisions requiring approval

### 11.1 Decisions this plan waits on

| Decision | Who | Unblocks | Note |
|---|---|---|---|
| D7, D17: Google OAuth user type, publishing status and ownership | Supervisor | FS-1 | Needs three facts first: whether the organisation has a Google Cloud Organization; the scope's category as the console shows it; and which account owns the shared calendar and whether it may create a project. Publishing does not verify the app. Personal mode (route D) would reverse the position recorded on 2026-12-14 |
| Backup procedure, and whether secure organisation-controlled storage already exists for a dump | Owner; supervisor for the storage | FS-2 | New; not yet numbered in the roadmap. Nothing is to be bought |
| **Owner verification of the registration domain list and the client-address settings**; then D15, the onboarding policy | Owner, now; supervisor for D15 | FS-3 | First task in this plan. Unverified until the owner checks production |
| D4, D6: employee management scope and password reset | Owner and supervisor | FS-6 | This plan recommends self-service reset by email plus admin deactivate and reactivate, with role grants staying outside the app |
| D9: administrator sync tools | Owner | The rest of FS-7: the audited administrator retry (stage B) | The visibility and reliability foundations (stages A, C1 and C2) are implemented on the unmerged feature branch. The retry is not: it also needs a migration for a new audit action, and so the migration procedure below |
| D3: booking editing | Owner | FS-8 | This plan recommends a narrow first scope |
| Notify the booker of an office cancellation (UX audit F01) | Owner | Part of FS-8 | |
| D5: booking policies | Supervisor | FS-9 | |
| Migration procedure after 0012 | Owner | FS-10, and any feature with a migration | New; recorded in the runbook as an open question |
| New development dependencies for browser tests | Owner | FS-11 | Roadmap rule 16 |
| Retention and erasure of personal data | Supervisor | Nothing in this plan | Raised in G8 for a decision; no build proposed |
| Recurring bookings back into scope | Owner | FS-12 | Currently "Out of scope" |
| D18: user-controlled appearance personalisation | Owner | Implementation of FS-13 | Accepted 2026-12-31 for design and prototyping only. Implementation is not approved and has no date; it needs a separate approval after the design is reviewed |

### 11.2 Dependencies between proposals

- FS-10 before any proposal that needs a migration (possibly FS-6, FS-8; certainly
  FS-12).
- FS-9 before FS-12 (an advance limit bounds a series).
- FS-8 before FS-12 (a series needs editing semantics).
- A4 (idle-aware worker, part of FS-7) before anyone reconsiders monitoring.
- FS-10 before FS-7's administrator retry (its audit action needs a migration), and
  before FS-13 if its preference is saved to the account.
- FS-3 is independent of everything, needs no code, and comes first.
- FS-1 is independent of the other proposals and should not wait for them.

### 11.3 Risks

| Risk | Mitigation |
|---|---|
| A password-reset flow introduces an account-takeover path | Reuse the reviewed registration token design; uniform answers; throttling; single use; end all sessions; a test suite in the style of `test_registration.py` |
| Changes to the sync engine break a subtle guarantee | Land FS-7's five changes separately; the existing sync tests stay green; no change to leases or revisions |
| Fixing U3 weakens the isolation between accounts sharing a browser | Keep the identity comparison and the cache clear; only the hiding changes |
| Free tiers change their terms | Section 6.3 is dated; re-read each provider's page before relying on a limit. The reported Google Calendar pricing change for 2027 should be read by the owner |
| The plan is treated as approved | Its status line, and the roadmap entry that links to it, say it is not |
| Scope grows during FS-8 | The narrow scope is stated as an acceptance boundary: same room, booker only, not started |

## 12. What Atrium should avoid building

| Do not build | Why |
|---|---|
| **Find a Room**, in any form | Cancelled on 2026-12-13 for a reason that still holds: four rooms |
| **Check-in and automatic no-show release** | No device at the doors; the host has no free scheduler to run a timed release; the vendor guidance itself warns against it without hardware; there is no local evidence of a no-show problem |
| **Reminders and notification emails beyond cancellation by the office** | No free scheduler; a daily mail allowance; the shared calendar already reminds people |
| **Two-way Google Calendar sync** | The database is the authority by design. Reading the calendar back adds a second source of truth, renewed channels and a webhook to a sleeping service |
| **Per-user Google Calendar connection and invitations** | Per-user OAuth multiplies the token problem FS-1 exists to remove |
| **More analytics dashboards** | Utilisation exists. Further questions are better answered by a one-off query (section 8.3) than a permanent screen |
| **Approval workflows, quotas, credits, waitlists** | Built for large or paid venues; four rooms and one office do not need rationing |
| **Private meetings** | Already out of scope (roadmap section 11); a privacy rule must cover every route before the first private booking exists |
| **A kiosk or door display** | Hardware, and deferred in the roadmap |
| **A keep-alive pinger or a paid always-on tier** | Against the project's rule and the zero-cost requirement |
| **A native or offline mobile app** | The phone layout is already purpose-built; offline booking cannot honour the overlap guarantee |
| **Microservices, a queue, a cache, a component kit, a state library** | One process and one database fit this load; each addition is something a successor must learn and operate |
| **A visual redesign** | The identity is coherent and accessible. FS-13 is not a redesign: Clay & Linen stays the default and any other appearance is one person's own choice. Arbitrary CSS, layout customisation, paid themes and a theme marketplace stay excluded |
| **In-app role granting** | Keeping it outside the app means no web request can create an administrator. That is a feature |

**Never introduce without evidence from Atrium's own data:** recurring bookings,
anything about no-shows, any limit on how much one person may book, and any new screen
for administrators.

## 13. Limitations and unverified findings

1. **Nothing was executed.** No test, build, server or query was run for this document.
   Behaviour described as "inferred" was reasoned from the code.
2. **Production was not inspected.** Unknown and needing owner verification: whether
   `CLIENT_IP_HEADER` or `TRUSTED_PROXIES` is set; whether `REGISTRATION_EMAIL_DOMAINS`
   is set and whether registration is still on; the Google OAuth publishing status
   today; whether sync currently works; whether any booking policy is set; which
   database role the API connects as.
3. **No real device, Safari, Firefox or screen reader was used.** The accessibility
   findings come from reading the code and computing contrast from the tokens. The
   impact of U3 (the visible flash) and U10 (invisible slots on touch) is inferred.
4. **How the host answers during a cold start** (a hung connection or a gateway error)
   was not observed; it determines how often U4's 30-second abort is reached.
5. **External sources.** Pages were read through a summarising fetch tool. Not opened
   or not confirmed: the category of `calendar.events.owned` (Google's public scope list
   does not show it; DEPLOYMENT.md records it as sensitive); what refresh token an
   unverified External app receives once In production; whether Google charges for
   sensitive-scope verification; whether the organisation has a Google Cloud
   Organization; **whether a manual snapshot on the database host's Free plan can be charged** (its
   pages neither confirm nor exclude it; treated as not free), whether one counts
   against the 1 GB of storage, and what snapshots or branches exist there today; for
   Personal mode: which account created the current Cloud project, whether the calendar
   owner's account may create one, which scopes Personal mode allows (Calendar is not
   named), whether its refresh tokens ever expire, and whether private extended
   properties written through one OAuth client are readable through another; Brevo's pricing and help pages (the 300-a-day limit is from search
   results); the reported Google Calendar "Scaled Tier" pricing from 1 April 2027;
   Google's verification requirements for publishing an External app; which FullCalendar
   plugins are premium; Playwright's licence text; the minimum compute size on the
   database host's free plan (used in the 180-hour estimate); vendor no-show statistics
   (search results only, vendor marketing).
6. **Line numbers** were spot-checked against `46d429b` for the findings in sections 3
   to 5 that quote them. Findings that name a file without a line were not individually
   re-checked line by line.
7. **Two possible defects** recorded in
   [API_REFERENCE.md](API_REFERENCE.md#inconsistencies-and-unverified-behaviour)
   (items 7 and 8) remain unverified; this assessment did not execute them either.
8. **Test counts** differ by method: the roadmap records 1533 backend tests as run by
   CI; a count of test functions in the source gives about 850 before parametrisation.
   Both describe the same suite.
9. **Later additions (2026-12-31).** The progress rows under FS-5 and FS-7 report work
   on an unmerged feature branch, supported by local automated tests only: no real
   browser, phone or screen reader, no real Google service and nothing in production.
   FS-13 rests on the owner's direction and on the token structure read in the code; no
   design, prototype, contrast calculation for other palettes or user research exists
   for it yet.
