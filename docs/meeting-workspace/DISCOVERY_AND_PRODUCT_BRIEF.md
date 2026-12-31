# Atrium Meeting Workspace: discovery and product brief

**Status: sprint working document, 2026-12-31.** Written on the branch
`feat/atrium-meeting-workspace`, created from `feat/atrium-ux-foundations` at `43a7e51`.
Nothing here is implemented, merged or deployed. It records the product decisions for
the sprint of 2026-12-31 to 2027-01-03 and the reasons for them. It does not change the
master roadmap; the roadmap is updated only when there is working code to report.

Zero additional cost, no production access and no external service are fixed
constraints of everything below.

## 1. Decisions made today

1. **The sprint builds one thing: a Meeting Workspace attached to a booking.** Agenda,
   notes, decisions and action items, plus a "My action items" page. Nothing else is
   started until that works end to end.
2. **The booking owns the workspace.** One workspace per booking, created the first time
   its owner opens it. There is no separate "meeting" record to create.
3. **Version 1 is private to the booker.** Atrium has no attendee list, so there is no
   honest way to say who else was in the meeting. Only the booker reads and edits the
   workspace. Office Administrators get no access: today they do not even see a
   booking's description, and notes are more sensitive than that.
4. **One exception, kept narrow: the person an action item is assigned to sees that
   item.** They see its text, due date and state, and the meeting's title, date, room
   and booker's name, all of which the schedule already shows every employee. They can
   mark it done. They do not see notes, agenda, decisions or anyone else's items.
5. **No real-time collaboration.** Items are saved one at a time; the notes field
   carries a version number so that a second tab cannot silently overwrite the first.
6. **Nothing about a workspace is sent to Google Calendar or by email.** The shared
   calendar is visible to everyone.
7. **Not in this sprint:** check-in, early release, recurring bookings, templates,
   carry-forward, issue reporting, reminders, analytics, AI of any kind, and
   personalisation beyond a separate design concept (D18 stays design-only).

**Accepted by the owner on 2026-12-31, after this checkpoint:** decisions 3 and 4, and
a name search for choosing an assignee (section 4.4). The owner's wording narrowed two
points, and both are now the rule: only the booker may change an action item's text,
due date or assignee, and employees are found by searching, not by listing. The
resulting permission model, the API boundaries, the screens and the security review are
in [DESIGN_AND_PERMISSIONS.md](DESIGN_AND_PERMISSIONS.md), which takes precedence over
this brief wherever the two differ.

## 2. What the reference products teach

Read from the products' own pages on 2026-12-31. Robin's help centre refused automated
reading, so its timings come from search snippets and are marked. Not found on the pages
read: a distinct "decision" element in Fellow, employee-facing issue reporting in Envoy,
and how Skedda treats clashing dates in a repeating series.

### 2.1 Meeting notes and follow-up

| Pattern | Problem it solves | How the reference does it | What Atrium does | Feasible here? | Cost, privacy, operations |
|---|---|---|---|---|---|
| One note per calendar event | Notes live somewhere unrelated to the meeting | Fellow links a note to every event automatically; a recurring series becomes one stacked history | One workspace per booking, created on first open | Yes: one table keyed by booking | None. Notes outlive a cancellation, as the booking row does |
| Typed items, not prose | Tasks and topics get lost in free text | Fellow has three primitives: talking points (checkable), action items (assignee, due date, tracked) and plain bullets; default sections Talking Points / Action Items / Notes | Fixed sections: agenda, notes, decisions, action items. Decisions are their own section, which Fellow does not have | Yes: plain rows, no rich editor | None |
| Action item with owner and date, created inline | Nobody owns the follow-up | Fellow: typed shortcut, assignee avatar, clock icon for the date; due dates are a paid feature there | An "add action" row: text, one owner from Atrium's employees, optional date | Yes, but needs a way to find an employee by name, which no endpoint offers today | A name search returning names only; see section 4.4 |
| A list of my action items across meetings | Follow-up is forgotten after the meeting | Fellow: "My action items" and "Assigned to others", each with its source meeting, overdue in red, and a "won't do" state | One page: assigned to me, and assigned by me to others; overdue computed when the page is read | Yes: one query, no scheduler | No reminders are possible without a scheduler; the page is the reminder |
| Before, during, after | Notes are written only afterwards, if at all | Teams: agenda at scheduling, a notes pane during, notes reachable from the past event | Entry points on the booking before it starts, a "happening now" state, and past bookings that show they have notes | Yes | None |
| Access follows the invitation | Who may read the notes | Teams: invitees view and edit, outsiders do not; the file belongs to the organiser | Atrium has no invitees, so access is stated outright: the booker, plus each assignee for their own item | Yes | **The main privacy decision of the sprint** |
| Carry unfinished items forward | Postponed topics vanish | Fellow: per-series setting or a manual "carry forward"; a one-time copy; its own help pages describe duplicate problems with linked copies | Not now. It needs a series to carry forward along, and Atrium has no recurring bookings | Only after recurrence, or with a manual "previous meeting" pick | Deferred |
| Send the recap | People who were absent | Fellow emails or posts notes; Google emails a document and attaches it to the event | A "Copy summary" of decisions and actions as plain text, for the booker to paste where they choose | Yes; no email is sent | Email would spend the mail allowance and could leak; the shared calendar must never carry notes |
| Real-time co-editing | Several note-takers | Fellow and Loop sync live with presence | Not built. One editor; a version check instead | Web sockets on a sleeping free host are fragile | Avoided |
| AI note-taker | Nobody wants to take notes | Google Meet shows a "capturing" badge to everyone, lets admins require consent, and stores a summary document in the organiser's Drive | Not built; section 7 | Needs an external model or local speech recognition | Cost, consent, retention: all unapproved |

### 2.2 Room operations

| Pattern | Problem it solves | How the reference does it | What Atrium could do | Feasible here? | Cost, privacy, operations |
|---|---|---|---|---|---|
| Check-in | Ghost bookings hold rooms | Envoy: a door tablet offers Check in from 5 minutes before to 5 after; also in its app. Robin: a configurable window (snippet) | A "Start meeting" action that also opens the workspace, so checking in has a benefit of its own | One timestamp. Voluntary: there is no device at the door | Low compliance makes any rate computed from it unreliable |
| Automatic release of no-shows | Unused rooms stay blocked | Envoy releases after 5 minutes by default; Robin after a threshold (snippet) | Not automatic. At most, show "not started" to others | A timed release needs a scheduler, which the free host does not have, and a calendar update | **A wrong release frees a room during a real meeting.** Rejected for now |
| End early | A meeting ends and the room stays booked | Envoy: End on the tablet shortens the event to the real end time | "End meeting now" shortens the booking and re-syncs the event | Possible, but it changes a booking's times, which Atrium has never allowed (B7, D3) | Belongs with booking editing (workstream H) |
| Recurring bookings | Weekly meetings | Skedda: repeat daily to yearly, edit one, "this and following" or all; an edited occurrence detaches | Ordinary rows sharing a series id | Fits the database; multiplies calendar sync calls | Out of scope in the roadmap; needs a decision |
| Booking rules | Hoarding | Skedda: windows, quotas, buffers, approvals | Maximum length and advance limit already exist as settings | Already there | Approvals and quotas are too much for four rooms |
| Amenity and capacity matching | Wrong room chosen | Robin: tagged equipment and filters. Envoy nudges when two people book a room for eight | Rooms already carry capacity and five amenity codes, shown when picking a room | Exists; a filter over four rooms adds little | Find a Room stays cancelled |
| Door display | Status at the room | Tablets with status colours and walk-up booking | Nothing | Hardware | Cost; an always-on screen would also keep the free service awake |
| Analytics | How rooms are used | Envoy: bookings per week, check-in rate, top rooms, a heat map | Utilisation by room exists in Admin | Exists | Booked time is not occupancy; no check-in data exists |

### 2.3 What we take, and what we leave

**Take:** typed items; inline action items with one owner and an optional date; a
cross-meeting list of my action items; one workspace per booking with entry points
before, during and after; an access rule stated outright; "won't do" as a third state
for an action item; a plain-text summary to copy.

**Leave:** automatic release and strike rules (timer, and the risk of freeing a room in
use); door displays (hardware); live co-editing (infrastructure); emailed recaps and
reminders (scheduler, mail allowance, leakage); approvals and quotas (no problem to
solve at four rooms); AI summaries (not approved); a template library (one fixed
structure is enough to start); Fellow's linked copies (a known source of duplicates).

## 3. Opportunity assessment

Scores are 1 (low) to 5 (high). For complexity, privacy impact and maintenance, higher
is worse. "Fit" is fit with a small, dependable tool for one office.

| Feature | User value | Frequency | Complexity | Backend | Frontend | Privacy and security impact | Testing | Maintenance | External dependency | Fit | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Meeting Workspace | 5 | 5 | 3 | Two tables, one router | One page, new components | 4: private notes | High: permissions | 2 | None | 4 | **This sprint** |
| Action items | 5 | 4 | 3 | Part of the above, plus a name search | A page and a picker | 3: cross-employee visibility | High | 2 | None | 4 | **This sprint** |
| Meeting history | 4 | 3 | 1 | A flag on the booking list | A mark on past bookings | 1 | Low | 1 | None | 5 | **This sprint**, minimal |
| Meeting templates | 3 | 3 | 2 | A table or constants | A picker | 1 | Low | 2 | None | 3 | Next cycle, after use shows what repeats |
| Meeting continuity | 4 | 3 | 4 | Needs recurrence first | Medium | 2 | Medium | 3 | None | 4 | Next cycle, behind recurrence |
| Recurring bookings | 4 | 3 | 5 | Series, conflicts, sync per instance | Large | 1 | Very high | 4 | None | 3 | Next cycle; needs a roadmap decision (out of scope today) |
| Room check-in | 2 | 4 | 2 | One column | A button | 1 | Low | 2 | None | 3 | Design only: without a door device it measures habit, not use |
| Early release | 3 | 2 | 3 | Changes booking times and the calendar event | A button | 1 | High | 3 | None | 3 | Next cycle, with booking editing (D3) |
| Automatic release | 2 | 2 | 5 | Needs a timer | Small | 1 | Very high | 5 | A scheduler | 1 | **Reject** |
| Room issue reporting | 3 | 1 | 2 | One table, admin list | A form, an admin panel | 1 | Low | 2 | None | 3 | Next cycle: cheap, but four rooms produce few reports |
| Equipment and amenities | 2 | 2 | 1 | Exists | Exists | 1 | – | 1 | None | 4 | Already built; no filter (Find a Room stays cancelled) |
| Booking reminders | 3 | 4 | 4 | Needs a timer and mail | Small | 2 | Medium | 4 | Scheduler, mail allowance | 2 | **Reject** for now; the shared calendar already reminds |
| Room analytics / admin insights | 2 | 1 | 2 | Queries on existing data | Charts | 1 | Low | 2 | None | 3 | Long-term; utilisation exists, and booked time is not occupancy |
| Personalisation | 3 | 2 | 3 | None for a prototype | Token sets | 2 | Contrast checks | 3 | None | 4 | **Design and prototype only** (D18) |
| AI meeting assistance | 3 | 3 | 5 | A model, storage, consent | Medium | 5 | High | 5 | A paid or self-hosted model | 1 | **Long-term research**; nothing built |

## 4. Where the workspace fits: architecture map

### 4.1 What exists (read in the code at `43a7e51`)

```
Browser (React, react-router, TanStack Query)
  /            SchedulePage      day and week grid, NewBookingDialog, BookingDetailsDialog
  /bookings    MyBookingsPage    upcoming | past and cancelled, BookingDetailsDialog
  /admin       AdminPage         rooms, all bookings, utilisation, audit (admins only)
  shared       ui/Dialog, Field, Button, Panel, Alert, Toast; AppShell (tabs; phone tab bar)

API /api/v1 (FastAPI)
  auth, registration     session cookie, CurrentEmployee / CurrentAdmin dependencies
  rooms                  list (capacity, description, five amenity codes)
  availability           what everyone sees: title, times, booker's NAME, is_mine
  bookings               create, mine, details (own only), cancel (own only), calendar retry
  admin                  rooms, bookings (no description), cancel on behalf, audit, utilisation
  health

PostgreSQL (migrations 0001 to 0012)
  employees (role: employee | admin)      bookings (employee_id, room_id, title,
  rooms                                     description, attendee_count, times, status)
  calendar_sync (one row per booking)     admin_audit (append-only)
```

Facts that shape the design:

- **Ownership is a single column**, `bookings.employee_id`. `get_own_booking` returns a
  booking only to its owner and answers 404 to everyone else, administrators included.
- **There is no attendee list**, only an optional head count. Nothing records who was in
  a meeting.
- **Visibility is already tiered.** Everyone sees title, time, room and the booker's
  name. Only the booker sees the description. Administrators see names and emails but
  not descriptions.
- **No endpoint lists employees.** Names appear only as "booked by" on the schedule and
  in the administrators' list.
- **Bookings are never deleted.** Cancelling sets a status; every foreign key to a
  booking is RESTRICT.
- **Notifications:** the only email Atrium sends is the registration link. There is no
  scheduler, and the hosted service sleeps when idle.
- **Request bodies are capped at 64 KiB.**
- **The production migration helper stops at 0012** (roadmap finding, FS-10). A new
  migration can be built and tested locally; it cannot reach production until that path
  is decided. This blocks deployment, not this sprint.

### 4.2 What is added

```
Browser
  /bookings/:id/meeting   MeetingWorkspacePage   overview, agenda, notes, decisions, actions
  /actions                MyActionsPage          assigned to me | assigned by me
  entry points            BookingDetailsDialog ("Prepare meeting" / "Open meeting notes"),
                          MyBookingsPage rows (a mark when a workspace has content)
  navigation              one new tab, "My Actions" ("Actions" on a phone)

API /api/v1
  Booker only (404 for anyone else):
  GET    /bookings/{id}/workspace                   creates nothing on read
  PUT    /bookings/{id}/workspace/notes             carries the version it edited
  POST   /bookings/{id}/workspace/items             client-chosen id, so a repeat is harmless
  PATCH  /bookings/{id}/workspace/items/{item_id}
  DELETE /bookings/{id}/workspace/items/{item_id}
  PUT    /bookings/{id}/workspace/agenda-order
  GET    /action-items/assigned-by-me
  Assignee only, a separate and smaller response shape:
  GET    /action-items/assigned-to-me
  PATCH  /action-items/{item_id}/status             open or done
  Any signed-in employee:
  GET    /employees/search?q=                       id and name; two characters or more; eight at most

PostgreSQL (migration 0013)
  meeting_workspaces   booking_id (PK, FK RESTRICT), notes, version, updated_at
  meeting_items        id, booking_id (FK), kind (agenda | decision | action), position,
                       text, state, assignee_id (FK, actions only),
                       due_on (actions only), done_at, created_at, updated_at
```

Nothing in `bookings`, `calendar_sync`, the booking routes or the calendar engine
changes. The workspace reads a booking; it never writes one.

### 4.3 The design questions, answered

| Question | Answer |
|---|---|
| What owns a workspace? | The booking. Its primary key is the booking's id |
| How is it stored? | Notes as one text field with a version; agenda items, decisions and action items as rows of one table distinguished by `kind`, with CHECK constraints so only an action item can have an assignee or a due date |
| Who may read it? | The booker. Nobody else, including administrators |
| Who may edit it? | The booker. An assignee may mark their own action item done or open again, and nothing else; reassigning it ends their access at once |
| Can action items be assigned to existing users? | Yes, to any active employee, validated on the server. One owner per item |
| A booking is cancelled | The workspace is kept and stays readable by the booker. It becomes read-only, except that action items can still be completed or reassigned: follow-ups may outlive a cancelled meeting |
| A booking is deleted | It cannot be: bookings are never deleted, and the foreign key RESTRICTs |
| An assignee is deactivated | The item keeps them as its owner, shown as inactive, and the booker can reassign it. Deactivated employees are not offered in the picker |
| Two people edit the same meeting | Only the booker can edit, so this means two tabs or two devices. Items are saved row by row, so the last change to one row wins without touching the others. Notes carry a version: saving a stale version is refused with 409 and the page keeps the unsaved text and offers to reload |
| A request is sent twice | Creating an item uses an id chosen by the client, so a repeated request finds the row and does nothing. Other changes are naturally repeatable |
| How is private information protected? | Every workspace route goes through the existing own-booking check and answers 404, never 403, to anyone else, so the existence of notes is not revealed. The assignee route returns a separate, smaller shape that cannot contain notes. Nothing is written to Google, email or logs. Tests cover each boundary |

### 4.4 The two boundaries that are new

Both were accepted by the owner on 2026-12-31.

- **A search of employee names.** The assignee picker needs it. `GET /employees/search`
  returns the id and full name of at most eight active employees whose name matches a
  query of two or more characters, to any signed-in employee. Names are already visible
  to everyone on the schedule, but only for people who have booked a room; this can
  find all of them. No email, role or other detail is included, and there is no page
  for browsing employees.
- **An assignee learns that a meeting produced a task for them.** They see the task and
  the meeting's title, date, room and booker's name, which the schedule already shows.
  They can change its state and nothing else. If the booker writes something private in
  the task text, the assignee reads it: the page says so where the task is written.

## 5. Meeting Workspace: product specification

### 5.1 Who it is for and the journey

1. An employee books a room, as today.
2. The booking's details offer **Prepare meeting**. It opens the workspace page.
3. Before the meeting they add agenda items and reorder them.
4. During the meeting they tick agenda items as discussed, write notes, record
   decisions and add action items with an owner and, optionally, a date.
5. Afterwards they return through My bookings (a mark shows which bookings have a
   workspace) to review decisions and follow up.
6. Each employee sees what they owe on **Actions**, across all meetings.

### 5.2 Sections

| Section | In version 1 | Not in version 1 |
|---|---|---|
| Overview | Title, date and time, room, booker, state (upcoming, happening now, ended, cancelled), link back to the booking | Editing the booking |
| Agenda | Add, edit, delete, reorder (buttons and keyboard, no drag library), tick as discussed | Time boxes, owners per topic, templates |
| Notes | One plain-text area that saves itself, with a visible saved / unsaved / saving / failed state; a warning before leaving with unsaved text | Rich text, mentions, attachments |
| Decisions | Add, edit, delete; each stamped with when it was recorded | Linking a decision to an agenda item |
| Action items | Add, edit, delete; one owner; optional due date; open, done, won't do | Several owners, comments, priorities, reminders |
| My action items | Assigned to me (open first, overdue marked in words) and assigned by me to others; each links to its meeting if I am the booker | Filters, grouping, search |
| Summary | "Copy summary": decisions and action items as plain text | Email, calendar attachment |

### 5.3 Rules

- Limits: notes 20,000 characters; item text 500; 100 items of each kind
  per workspace. All enforced on the server.
- A workspace may be prepared for an upcoming booking and written for an ended one;
  there is no time lock. An ended meeting's notes stay editable, as in the products
  studied.
- "Happening now" and "overdue" are computed when the page is read. Nothing runs on a
  timer.
- Dates are office dates (`Asia/Kuwait`), like every other date in Atrium.

## 6. Sprint scope and acceptance

### 6.1 In scope

Migration 0013 with its tests; the routes of section 4.2; the workspace page and the
actions page; entry points from booking details and My bookings; the tests of 6.2;
documentation of what was built, labelled as branch-only.

### 6.2 Acceptance criteria

1. From a booking of mine I reach its workspace in one click, on desktop and phone.
2. Agenda items can be added, edited, reordered, ticked and deleted, and survive a reload.
3. Notes save themselves without a Save button, show whether they are saved, and are
   not lost when a save fails. Leaving the page, inside Atrium or by closing the tab,
   is stopped while notes are unsaved or a save has failed.
4. A stale notes save is refused and my text is kept.
5. Decisions and action items can be created, edited and deleted; an action item takes
   an active employee as owner and an optional date; an unknown or inactive owner is
   refused by the server.
6. Another employee, and an administrator, get 404 for my workspace on every route.
7. An assignee sees their item on Actions, can mark it done, and cannot read or change
   anything else; the response they receive contains no notes.
8. A cancelled booking's workspace is readable, its content cannot be changed, and its
   action items can still be completed.
9. Creating an item twice with the same id leaves one item.
10. Existing booking, cancellation, availability, calendar sync, admin and sign-in
    tests pass unchanged. The migration upgrades from 0012 and downgrades cleanly when
    empty, and refuses to downgrade when it would lose data, as 0012 does.
11. Type check, lint and production build pass.

Security criteria added with the accepted privacy decisions. Each is proved by a test
that calls the API directly, not through the page:

12. A booker gets 404 on every workspace route of a booking that is not theirs, and an
    item id from another workspace matches nothing.
13. An assignee gets 404 on every booker route of the meeting their item came from.
14. The assigned-to-me response contains only the item's id, text, due date, state and
    completion time, and the meeting's title, date, room and booker's name.
15. An assignee sees and can change only items assigned to them; the only change open
    to them is open or done.
16. After reassignment the previous assignee no longer sees the item and gets 404 on
    changing it.
17. An administrator gets 404 on every workspace route of another employee's booking,
    and no admin route returns workspace content.
18. Employee search returns only id and name, needs two characters, returns at most
    eight, omits inactive accounts and accounts that cannot sign in, refuses a
    signed-out caller, and refuses an employee who has searched more than the allowed
    number of times in the window.
19. An unknown, inactive or malformed assignee is refused with one message and nothing
    is written; an item whose assignee was later deactivated shows that to the booker
    and can be reassigned.
20. "Not yours" and "does not exist" give the same answer.
21. No workspace text reaches Google Calendar, email, logs or the admin audit trail.

### 6.3 Explicitly out

Everything listed under "Not in this sprint" in section 1; any change to bookings,
rooms, calendar sync, sign-in or the admin area; any new dependency; any deployment.

### 6.4 Risks and open points

| Item | Position |
|---|---|
| The access rule (owner only, plus the assignee exception) | Accepted by the owner, 2026-12-31 |
| The employee name search | Accepted by the owner, 2026-12-31, as a search and not a list |
| Migration number | This sprint uses 0013. The assessment of FS-7 stage B also assumed 0013; whichever lands second takes 0014 |
| Reaching production | Blocked on the migration path after 0012 (FS-10). Not a sprint blocker |
| PR #8 | Still open, so its documentation is not on this branch's base beyond `21d009e`; reconciliation is outstanding |
| Real-browser and screen-reader checks | Not possible in the automated tests; a manual pass is planned for 3 January and will be reported as done or not done |
| Retention | Notes are personal data kept as long as the booking. No deletion route exists for bookings either; a workspace can be emptied by its owner |

## 7. AI note-taking: position

Nothing with AI is built or proposed for approval in this sprint.

| Step | Needs an external service? | Position |
|---|---|---|
| Notes written by the user | No | Built this sprint |
| Structured agenda, decisions, action items | No | Built this sprint |
| "Copy summary" assembled from the typed items | No: it is a list, not a summary written by a model, and is labelled as such | Built this sprint |
| Extracting decisions or actions from free notes | Yes, a language model, for anything better than keyword matching. A keyword version would be a fake and is not offered | Future proposal |
| AI-written summaries | Yes | Future proposal |
| Transcription | Yes, or heavy local speech recognition; needs consent from every participant, a visible indicator, retention and deletion rules | Long-term research |

Any of the last three needs explicit approval of cost, provider, consent and data
handling first. Typed items are the right preparation for them: a model would fill the
same structure a person fills today.

## 8. Remaining schedule

- **1 January:** screen-by-screen specification, an isolated prototype in the existing
  visual language, the final data and permission model, and the separate
  personalisation concept.
- **2 January:** the vertical slice, in the order database, API and permissions,
  frontend, entry points.
- **3 January:** full test runs, migration tests, a manual desktop and phone pass,
  documentation, a demonstration guide and the next roadmap.
