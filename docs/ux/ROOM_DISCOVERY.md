# Room Discovery: approved product decisions

Status: **cancelled** by the owner on 2026-12-13 (production has four rooms; see
`docs/ATRIUM_MASTER_ROADMAP.md`, section 4.3). Kept as a record only. Earlier status:
approved in principle, not implemented (2026-12-12). This records the decisions
and constraints that the implementation must follow. The full proposal, with wireframes,
the state table, the component breakdown, edge cases and the test strategy, is kept with the
UX audit material (`atrium-ux-baseline/2026-12-12-room-discovery/PROPOSAL.md`). Where the
two differ, this document wins.

Related: `docs/V2_SPEC.md` B.3 (calendar contract) and B.4 (Smart Room Finder).

## 1. Decisions

| # | Decision |
|---|---|
| D1 | **A separate `/find` page** inside the Room Schedule area. It is not a new navigation item: "Room Schedule" stays highlighted on `/find`. The search criteria live in the URL (`date`, `start`, `duration`, `people`, `amenities`). |
| D2 | **Start time + duration** (30 min, 1 h, 1 h 30, 2 h, 3 h, 4 h; default 1 h), with the resulting end time shown beside it. |
| D3 | **Rooms with unknown capacity** go in a separate **"Check the fit"** section, **never as confirmed matches**. Booking one sends no `attendee_count` (the server refuses a count for a room of unknown capacity). |
| D4 | **After booking, the user stays on Find**, with a confirmation and a **"View in schedule"** link to that day and room. Results refresh. |
| D5 | **Phasing.** Phase 1 is frontend only, on the existing API. Phase 2 (backend: `GET /rooms/find` per B.4, and booking policies readable by employees) starts **only after Phase 1 has been implemented, tested and evaluated**. |

Result groups (Phase 1):

1. **Available.** Free for the whole interval, capacity **known** and ≥ people (or people
   not given), all requested amenities **listed**. Order: smallest sufficient capacity,
   then name (B.4); by name when people is not given.
2. **Check the fit.** Free for the whole interval, but the match isn't confirmed:
   capacity unknown while people is given, and/or a requested amenity isn't listed for
   the room. Each card says what is unconfirmed or missing, in words.
3. **Busy at this time.** It would match but is booked during the interval. Up to 3
   nearby start times (±2 h, same duration, B.4).
4. **Doesn't fit.** Known capacity < people. Collapsed, never suggested.

## 2. Review points: binding design rules

### R1 Reuse cached availability; no unnecessary requests

- **Fetching:**
  - Data comes from `useRooms()` and `useAvailabilities()` with the **same query keys**
    (`day`, `roomId`) as the Day view, so moving between Schedule and Find reuses the
    cache.
  - Only a **date change** fetches anything new (one request per active room for that
    day, and only for days not already cached).
  - Changing start, duration, people or amenities **never makes a request**: it filters
    and ranks data already in memory.
- **Refreshing:**
  - Refresh uses the existing `QUERY_DEFAULTS` (refetch on window focus and on the
    existing interval) — not a new polling loop.
  - After a booking, or a 409 in the dialog, only the affected day's availability for
    the booked room (and the rooms list on a "room not available" 409) is invalidated.
  - "Next working day" fetches exactly one more day.
- **Debouncing:** typing in the people field is debounced for the live summary only;
  filtering itself is synchronous and local.
- **Tests:** assert the request log (`fakeApi.calls`): no new `/availability` call when
  start, duration, people or amenities change; one call per room on a date change; none
  on returning to a cached day.

### R2 Office time zone, office hours and booking policies

- **Time zone:**
  - Every date and time is in the office time zone (`OFFICE_TIME_ZONE`), whatever the
    device's zone, through the existing `lib/time.ts` helpers. No `new Date()` local-time
    arithmetic.
  - The finder checks that `availability.timezone` equals `OFFICE_TIME_ZONE`. If not, it
    shows an error instead of results, and does not guess.
- **Office hours and working days** come **only from the server**: each day's `window`
  and `is_working_day` in `/availability`. Start options are built from that window and
  `slot_minutes` with `bookableRanges` / `startOptions` / `endOptions`. Hours, slot size
  and working days are never hard-coded.
- **Booking policies:**
  - The advance-booking window and the maximum duration are not readable by employees
    today (`/admin/policies` is admin-only). Phase 1 **does not re-implement them**.
  - The finder offers durations up to 4 h, inside the 8 h technical maximum, and a
    policy refusal is shown in the booking dialog in the **server's own words** (422).
  - Phase 2 adds an employee-readable policies source so these limits apply before the
    dialog.
- **"Now":** past slots are excluded with the existing `useNow` clock, the same way the
  schedule and dialog do it. If the chosen start passes while the page is open, the
  selection moves to the next slot with a notice; it never books in the past.

### R3 Unknown room capacity and amenities

- **Unknown capacity** (`capacity: null`) is never treated as "fits" or "too small":
  - "Capacity not listed" when people is given;
  - "Check the fit" section only (D3);
  - excluded from capacity ranking;
  - no `attendee_count` sent.
- **Amenities are "listed", not "absent".** An amenity that isn't in a room's list may be
  unrecorded rather than missing.
  - Cards say **"Not listed: Whiteboard"**, not "No whiteboard".
  - Such rooms go to "Check the fit", never "Doesn't fit".
- **The filter offers only the known codes** (`AMENITY_LABELS`). A code the server adds
  later is still shown on cards through `amenityLabel()` and never breaks the page.
- **Room data** is shown as the server sends it (name, capacity, description, amenities);
  the finder never infers missing values.

### R4 The backend stays authoritative; no duplicated business rules

- **Results are advisory.** `POST /bookings` remains the guarantee for:
  - booking rules (422);
  - capacity, re-checked under the room lock (422);
  - conflicts (409);
  - inactive rooms (409).
- **Errors are not re-implemented.** The finder doesn't re-implement these checks to
  block a booking, and their messages are the existing dialog's (409) or the server's
  own text (422).
- **One implementation of the slot rules.** Free/busy, slot grid and window logic come
  only from the existing `lib/schedule.ts` functions, the same ones the dialog uses. The
  new `lib/finder.ts` composes them (match, group, rank, nearby times); it doesn't
  re-derive them.
- **Ranking and suggestion rules follow `V2_SPEC.md` B.4** exactly, so Phase 2 can move
  them server-side without changing the UI.
- **Booking goes through the existing `NewBookingDialog`.** It gains only prefill props
  (`initialEnd`, `initialAttendees`) and still re-reads availability and validates as
  today.

## 3. Scope boundaries

- **Phase 1 changes:** new frontend page and components, `NewBookingDialog` prefill
  props, entry points on the Schedule, navigation highlighting.
- **Phase 1 does not touch:** the API, the database, migrations, or deployment
  configuration.
- **Not in scope:** searching across several days, recurring bookings, moving or
  rescheduling existing bookings (B.1/B.7 defer room moves), and ranking by historical
  demand.
- **Phase 1 limits, accepted:**
  - one availability request per active room per day (fine to about 30 rooms);
  - policy limits are known only when booking;
  - results are advisory (a 409 is still possible).
