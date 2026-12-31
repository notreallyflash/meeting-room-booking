# Atrium Meeting Workspace: design, permissions and security review

**Status: implemented on the feature branch `feat/atrium-meeting-workspace`; not merged,
not deployed, not available in production.** Where the build differs from this design,
[IMPLEMENTATION_NOTES.md](IMPLEMENTATION_NOTES.md) says how and why. It follows
[the discovery brief](DISCOVERY_AND_PRODUCT_BRIEF.md) and the two privacy decisions the
owner accepted on 2026-12-31. The prototype that goes with it is
[prototype/meeting-workspace.html](prototype/meeting-workspace.html): one file, sample
data, connected to nothing.

## 1. Accepted privacy decisions

**Decision 1: a workspace is private to the booker.**

- The booker reads and edits everything in the workspace of their own booking.
- Office Administrators get no access to notes, agenda, decisions or action items
  because of their role.
- The employee an action item is assigned to can reach that one item: its text, due
  date and state, and the meeting's title, date, room and booker's name. Nothing else.
- The assignee may change the state of their item. Only the booker may change its text,
  due date or assignee.
- Reassigning an item removes the previous assignee's access at once.
- If an assignee becomes inactive the item is kept, the booker sees that the assignee
  is inactive, and the inactive account cannot reach it.
- The place where an item is assigned says what the assignee will see.
- No shared editing, comments, public notes or administrator access in version 1.

**Decision 2: employee lookup for assignment only.**

- A signed-in employee may search active employees by name.
- The answer holds an id and a display name, nothing else.
- A search needs at least two letters or digits and returns at most eight people.
- Each employee may run a limited number of searches in a period; see section 5.3.
- Inactive accounts are excluded. So are accounts that cannot sign in. Atrium has no
  service-account type today; an employee row without a password is the nearest thing
  and is excluded on that ground.
- There is no page for browsing employees.

## 2. Permission matrix

"Other employee" is any signed-in employee who is neither the booker nor the assignee of
the item in question. An administrator who booked the room is the booker; an
administrator who was assigned an item is an assignee. The role adds nothing.

| Action | Booker | Assignee of that item | Other employee | Administrator (role alone) | Signed out |
|---|---|---|---|---|---|
| Read the workspace (agenda, notes, decisions, all action items) | Yes | No (404) | No (404) | No (404) | 401 |
| Edit notes | Yes | No | No | No | 401 |
| Add, edit, reorder, tick, delete agenda items | Yes | No | No | No | 401 |
| Add, edit, delete decisions | Yes | No | No | No | 401 |
| Add an action item; set or change its text, due date, assignee | Yes | No | No | No | 401 |
| Delete an action item | Yes | No | No | No | 401 |
| See one action item with the meeting's title, date, room and booker's name | Yes | Yes, their own only | No | No | 401 |
| Mark an action item done or open again | Yes | Yes, their own only | No (404) | No (404) | 401 |
| Mark an action item "won't do" | Yes | No | No | No | 401 |
| List "assigned to me" | Own items | Own items | Empty list | Empty list unless assigned | 401 |
| List "assigned by me" | Items in own bookings | – | Empty list | Empty list unless they booked | 401 |
| Search employee names | Yes | Yes | Yes | Yes | 401 |
| See that a workspace exists for someone else's booking | – | No | No | No | 401 |

The admin area is unchanged: its booking list, search, audit trail and utilisation
never read the two new tables.

## 3. Ownership edge cases, from the existing booking model

Read in the code at `43a7e51`.

| Case | What the model does today | Workspace behaviour |
|---|---|---|
| Who owns a booking | `bookings.employee_id`, set to the signed-in employee when the booking is created. Nothing changes it afterwards | That employee is the booker for the life of the workspace |
| Booking created by an administrator for someone else | Not possible. The admin API has no route that creates a booking; an administrator books through the same route as everyone and owns what they book | No special case. If booking on behalf is ever added, who owns the workspace must be decided then |
| Booking cancelled by an administrator on the booker's behalf | Status becomes cancelled, `cancelled_by` records the administrator; the owner is unchanged | The workspace stays with the booker. The administrator still has no access |
| Booking cancelled by the booker | Status becomes cancelled; the row is kept | Workspace kept and readable. Agenda, notes and decisions are read-only. Action items can still be completed, reopened, dropped or reassigned, because follow-ups can outlive the meeting. No new items |
| Booking ended | Nothing changes on the row | Fully editable; notes are often finished afterwards |
| Booking deleted | Cannot happen; bookings are never deleted and the foreign key is RESTRICT | – |
| Booker deactivated | Their sessions are revoked and they cannot sign in | Nobody can read the workspace. Assignees keep their items, which still show the booker's name. If the booker is reactivated, everything is as they left it |
| Assignee deactivated | They cannot sign in, so no route answers them | The item is kept. The booker sees the name marked "no longer active" and can reassign. If the person is reactivated while still assigned, they see the item again |
| Assignee is the booker | – | Allowed; "Me" is the first suggestion in the picker |
| Item reassigned | – | The item leaves the previous assignee's list on their next request. No history of earlier assignees is kept |
| Two employees with the same name | Names are not unique | The picker cannot tell them apart without showing more than a name. Left as an open risk (section 9) |

## 4. Journeys

### 4.1 The booker

1. **Arrive.** From Room Schedule or My Bookings, open a booking of mine. The details
   dialog shows **Prepare meeting** (upcoming, nothing written yet) or **Meeting notes**
   (anything written, or the meeting has started). My Bookings rows with a workspace
   show a small "Notes" link. Both go to `/bookings/<id>/meeting`.
2. **Prepare.** Type a topic, press Enter, type the next. Reorder with the arrow
   buttons or Alt+Up / Alt+Down.
3. **During the meeting.** Tick topics as they are discussed. Write in Notes; it saves
   itself. Type a decision and press Enter. Add an action: text, then an owner by typing
   two letters of a name, then a date if there is one.
4. **Afterwards.** Come back from My Bookings (Past). Finish the notes. **Copy
   summary** puts the decisions and actions on the clipboard as plain text.
5. **Follow up.** **My Actions**, "Assigned by me": what is still open, who owns it,
   and a link back to the meeting.

### 4.2 The assignee

1. **My Actions** shows a count of open items assigned to me.
2. Each item shows its text, its due date in words ("Due Thursday 14 January",
   "Overdue since Monday 4 January"), and "From *Quarterly planning*, Thursday 7 January,
   Cedar Room, booked by Layla Hassan".
3. Ticking the item marks it done. It can be opened again.
4. There is no link to the meeting, because the assignee cannot open it. If the item is
   reassigned or deleted it is simply no longer in the list.

### 4.3 Anyone else

Opening `/bookings/<id>/meeting` for a booking that is not theirs shows "This meeting
workspace isn't available", the same words as for a booking that does not exist, with a
link to My Bookings.

## 5. API and data-access boundaries

All routes are under `/api/v1`, need a session, and pass the existing origin check and
64 KiB body limit. Two families of routes exist on purpose, so that no route serves both
roles and no response shape is shared between them.

### 5.1 Booker routes

Every one starts with the existing `get_own_booking(db, employee.id, booking_id)`. No
result means 404 with the same body as an unknown booking.

| Route | Does | Notable answers |
|---|---|---|
| `GET /bookings/{id}/workspace` | Returns booking summary, notes with their version, agenda, decisions, action items (assignee as id, name, active). Creates nothing | 404 |
| `PUT /bookings/{id}/workspace/notes` | Body: `notes`, `base_version`. Saves if the version matches, and increases it | 409 with the current version if it does not match; 409 if the booking is cancelled; 422 over 20,000 characters |
| `POST /bookings/{id}/workspace/items` | Body: `id` (chosen by the client), `kind`, `text`, and for an action `assignee_id`, `due_on`. Appends at the end | 201; 200 with the existing item if this id already exists in this workspace with the same kind; 409 if the id exists anywhere else; 409 if cancelled; 422 for limits or an assignee who is not an active employee |
| `PATCH /bookings/{id}/workspace/items/{item_id}` | Changes text, state, assignee or due date. The item must belong to this booking | 404 if it does not; 409 for content changes on a cancelled booking; 422 as above |
| `DELETE /bookings/{id}/workspace/items/{item_id}` | Deletes. Repeating it is harmless | 204; 404 only for a booking that is not mine |
| `PUT /bookings/{id}/workspace/agenda-order` | Body: every agenda item id, in order | 409 if the list is not exactly the current set |
| `GET /action-items/assigned-by-me` | Action items in my bookings, open first. Joined on `bookings.employee_id = me` | – |

### 5.2 Assignee routes

Neither takes a booking id, and neither touches `meeting_workspaces`.

| Route | Does | Notable answers |
|---|---|---|
| `GET /action-items/assigned-to-me` | Items where `assignee_id = me`. Each: `id`, `text`, `due_on`, `state`, `done_at`, and `meeting` with `title`, `date`, `room_name`, `booked_by`. `booking_id` is included only when I am also the booker | – |
| `PATCH /action-items/{item_id}/status` | Body: `state`, `open` or `done`. One UPDATE with `WHERE id = :id AND kind = 'action' AND assignee_id = :me` | 404 when no row matches, whatever the reason; 422 for any other state |

The response model for these routes has exactly the fields listed. It has no notes,
agenda or decision field to fill by mistake.

### 5.3 Employee lookup

`GET /employees/search?q=<text>`

- `q` is trimmed; it must hold at least two letters or digits, or the answer is 422.
  At most 60 characters.
- Matches the start of any word of the full name, case-insensitively, with `%`, `_` and
  `\` escaped as the admin search already does.
- Only rows with `is_active` and a password. At most eight, ordered by name. The caller
  can find themselves.
- Response: a list of `{ "id", "name" }`. The model has only those two fields. The
  answer does not say whether more people matched.
- **Throttled per employee.** Each search is counted against the signed-in employee
  in the existing `login_throttles` table (one atomic upsert, as sign-in attempts are
  counted, under a key of its own). More than 40 searches in one window (the sign-in
  window, 15 minutes by default) is refused with 429 and `Retry-After`. The counter is
  in the database, so it holds across processes and restarts. Typing one name costs
  one to three searches because the page waits for a pause before asking; that wait is
  a courtesy to the server, not a control.
- **What this does not prevent.** In an office of a few dozen people, thirty searches
  of eight names each are enough to collect most names within one or two windows. The
  limit slows collection and makes it visible in the counter; it cannot stop it. The
  names of everyone who books a room are already shown on the schedule.

### 5.4 Data model (migration 0013)

```
meeting_workspaces
  booking_id   uuid PK, FK bookings(id) ON DELETE RESTRICT
  notes        text NOT NULL DEFAULT ''        CHECK length <= 20000
  version      integer NOT NULL DEFAULT 0      CHECK >= 0; raised by each notes save
  notes_saved_at timestamptz NULL
  created_at, updated_at

meeting_items
  id           uuid PK (chosen by the client)
  booking_id   uuid NOT NULL, FK meeting_workspaces(booking_id) ON DELETE RESTRICT
  kind         text   CHECK IN ('agenda','decision','action')
  position     integer NOT NULL
  text         text NOT NULL  CHECK 1..500 characters, not blank
  state        text NOT NULL DEFAULT 'open'
                 CHECK agenda: open|done; action: open|done|dropped; decision: open
  assignee_id  uuid, FK employees(id) ON DELETE RESTRICT; only for an action
  due_on       date;                                      only for an action
  done_at      timestamptz; set exactly when state = 'done'
  created_at, updated_at
  INDEX (booking_id, kind, position)
  INDEX (assignee_id) WHERE assignee_id IS NOT NULL
```

- The workspace row is created by the first write (`INSERT ... ON CONFLICT DO
  NOTHING`), in the same transaction as that write. Reading creates nothing, so opening
  a workspace leaves no trace.
- Each request is one transaction. A write locks the workspace row first, which makes
  the per-kind limit of 100 items and the positions safe against two requests at once.
- Every item is one line of text; there is no detail field. What an assignee is shown
  is the whole action item, with nothing hidden behind it.
- `GET /bookings/mine` gains one additive field, `has_workspace`, for the "Notes" mark.
  It is the only change to an existing route. Nothing changes in `bookings`,
  `calendar_sync`, availability or the admin routes.
- Downgrade drops both tables only when they are empty, and refuses otherwise, as 0012
  does.

## 6. Security review: how the backend enforces each rule

Frontend route guards are a convenience. Each rule below holds for a direct API call
with any valid session.

| Requirement | Enforcement | Test |
|---|---|---|
| A booker cannot reach another employee's workspace | Every booker route loads the booking through `get_own_booking`, which filters on `employee_id` in SQL. Items are then loaded with `booking_id` from that booking, never from the request alone, so an item id from another workspace matches nothing | Every booker route, called by a second employee and with an item id from another workspace: 404, nothing changed |
| An assignee cannot retrieve the full workspace | They are not the booker, so the booker routes answer 404. The assignee routes select from `meeting_items` joined to `bookings` and `rooms` for four named columns, and never read `meeting_workspaces` | An assignee calls each booker route: 404. The assigned-to-me response is compared field by field with an allowed list, with notes, agenda and other items present in the database |
| An assignee can retrieve only their own items | `WHERE assignee_id = :current_employee` in the query itself | Two assignees in one workspace each see only their own item |
| A reassigned employee loses access at once | Access is the `assignee_id` column read on each request; nothing is cached or granted separately | Assign to A, reassign to B: A's list no longer has it and A's status change is 404 |
| An administrator cannot bypass by role | No workspace route uses `CurrentAdmin`, and no admin route reads the new tables | An administrator calls every route for another employee's booking: 404. The admin booking list and search return no workspace content |
| Employee lookup returns only approved fields | A response model with `id` and `name` only; query filters `is_active` and `password_hash IS NOT NULL`; minimum length, result limit and a per-employee search limit enforced on the server | Response keys asserted exactly; inactive and password-less accounts absent; one-character query 422; never more than eight; signed out 401; the search after the limit is 429 |
| Invalid or inactive assignees | On create and on any change of assignee the id must be an active, sign-in-capable employee, checked in the same transaction. Unknown, inactive and password-less accounts get the same 422 message, so the route does not reveal which accounts exist; an id that is not a UUID at all is an ordinary validation error and reveals nothing | Unknown id, inactive employee, account without a password, malformed id: 422 and no row written. An item whose assignee was deactivated later can still be edited and reassigned by the booker |
| An inactive account cannot reach its items | The session lookup already refuses inactive employees, so no route answers them | Deactivate an assignee: their session gets 401; the booker's view marks them inactive |
| Existence is not revealed | 404 for "not yours" and "does not exist" alike, with one message. Lists are empty rather than refused | Same status and body for both cases |
| Nothing leaves the database | No workspace text is written to logs, to Google Calendar, to email or to the admin audit table | The calendar event body and captured logs are checked after workspace writes |
| Duplicate and partial writes | Client-chosen ids make creation repeatable; one transaction per request; a failed validation writes nothing | A repeated POST leaves one row. A forced failure mid-request leaves no workspace row and no item |
| Browser side | Workspace data lives in the same in-memory query cache that is already cleared when the signed-in identity changes. Nothing is put in browser storage | Existing identity-change tests extended to the new queries |

## 7. Screens

The prototype shows each of these with sample data. Everything uses existing tokens and
components (Panel, Button, Field, Alert, Toast, Dialog); no new colours.

### 7.1 Entry points

- **Booking details dialog**, own bookings only: a secondary button above Close,
  "Prepare meeting" or "Meeting notes" (section 4.1). Cancel booking keeps its place and
  its two-step confirmation (`fb26e15`).
- **My Bookings**: a row with a workspace shows a quiet "Notes" link beside its status.
- **Navigation**: a third tab, "My Actions" ("Actions" in the phone's bottom bar), with
  the number of open items assigned to me when it is not zero.

### 7.2 Meeting Workspace, desktop (1024px and wider)

- **Header:** a "My Bookings" back link; the booking's title as the page title; one line
  of date, time, room; a state mark (Upcoming, Happening now, Ended, Cancelled); on the
  right, "Copy summary".
- **Privacy line**, always visible under the header: "Only you can see this workspace.
  Someone you assign an action to sees that action only."
- **Two columns.** Left, wider: Agenda, then Notes. Right: Decisions, then Action items.
  The right column is where things are captured while the notes stay in view.
- Between 640px and 1024px the columns stack in the order Agenda, Notes, Decisions,
  Action items.

### 7.3 Meeting Workspace, phone (under 640px)

- The header wraps to title, then meta, then state. "Copy summary" moves to the end of
  the page.
- A row of four section buttons, Agenda, Notes, Decisions, Actions, each with its
  count, stays under the app bar. One section is shown at a time, so the notes field is
  never below a long agenda.
- Controls are 44px tall. The notes field uses 16px text, which also stops iOS from
  zooming the page on focus. The existing bottom tab bar stays.

### 7.4 My Actions

- Two views chosen by a pair of buttons like the Upcoming / Past pair on My Bookings:
  **Assigned to me** and **Assigned by me**.
- Assigned to me: open items first, by due date with undated last; then done items.
  Each has a checkbox, the text, the due date in words, and the "From ..." line.
- Assigned by me: the owner's name (or "no longer active"), the state, and "Open
  meeting". Items I assigned to myself appear under Assigned to me only.

## 8. Section behaviour and states

### 8.1 Notes: the writing experience

Writing must feel like a notepad, not a form.

- One large field with 16px text and a 24px line, at least twelve lines tall, growing
  with its content. No label above it other than the panel title, no character counter
  until the last tenth of the limit.
- **It saves itself**: about a second and a half after typing stops, when the field
  loses focus, on Ctrl+S or Cmd+S, and when the page is left. There is no Save button to
  remember.
- A quiet status beside the panel title says where things stand:

| State | Shown | Notes |
|---|---|---|
| Nothing written | Placeholder: "Write as the meeting goes. Notes save themselves." | – |
| Typing | "Unsaved changes" | Muted text |
| Saving | "Saving..." | Appears only if the save takes longer than half a second |
| Saved | "Saved at 10:42" | Not announced to screen readers each time |
| Save failed | An alert under the title: "Notes not saved. Your text is still here." with **Try again**. Retries by itself after 5, 15 and 30 seconds | Announced. The field stays editable and keeps every character |
| Changed elsewhere (409) | "These notes were changed in another tab or on another device." with **Keep my version** and **Load the other version** | My text stays in the field until I choose |
| Leaving with unsaved or failed text | Closing or reloading the tab: the browser's own "leave site?" prompt. Moving inside Atrium: the move is held and the notes are saved first; if they save, the move continues. If the save fails, a dialog offers **Stay and try again** or **Leave without saving** | The application is mounted on a data router so that the router's blocker can hold the move |
| Cancelled booking | Read-only, with the reason stated once at the top of the page | – |

Unsaved text is held in memory only. Atrium keeps nothing about a signed-in person in
browser storage, so a crashed tab can lose at most the last second or two of typing.

### 8.2 Agenda

- An "Add a topic" field at the end of the list. Enter adds the item and leaves the
  cursor in the field for the next one.
- Each item: a checkbox ("Discussed"), the text, and Move up, Move down, Delete. Click
  the text to edit in place; Enter saves, Escape cancels. Alt+Up and Alt+Down move the
  focused item. A discussed item is struck through and muted but stays in place.
- A new item appears at once and is confirmed by the server. If that fails, the item
  stays in the list marked "Not saved" with **Try again** and **Remove**; its text is
  not lost.
- Delete is two steps in place, as destructive actions are elsewhere in Atrium: the
  delete button turns into **Delete** and **Keep**.
- Empty: "No agenda yet. Add the topics you want to cover."

### 8.3 Decisions

- An "Add a decision" field; Enter adds. Each decision shows its text and when it was
  recorded. Edit in place; delete in two steps.
- Empty: "No decisions recorded."

### 8.4 Action items

- Adding: the text field first; then Owner and Due date on one line, and **Add
  action**. Enter in the text field moves to Owner.
- **Owner** is a search field: type two letters, choose from at most eight names with
  the arrow keys or by touch. "Me" is offered before typing. Under it, once someone
  else is chosen: "*Name* will see this action and the meeting's title, date, room and
  your name. Nothing else from this workspace."
- An action may have no owner yet; it then shows "Unassigned" and appears to nobody
  else.
- Each item: a checkbox (done), the text, the owner, the due date in words, and an
  **Edit** button that opens the item in place with its text, owner, due date,
  **Won't do** and **Delete**. "Won't do" items are struck through and labelled in
  words.
- Changing the owner of an existing item to someone else asks once: "*Name* will see
  this action. *Previous name* will no longer see it."
- An owner who is no longer active is shown as "*Name* (no longer active)" with
  **Reassign**.
- Overdue is said in words, "Overdue since Monday 4 January", never by colour alone.
- Empty: "No action items. Add one when someone takes something on."

### 8.5 Page states

| State | What is shown |
|---|---|
| Loading | The header and four panel outlines with placeholder lines; after a few seconds the existing "taking longer than usual" notice |
| Load failed | An alert with **Try again**; no empty panels that could be mistaken for an empty workspace |
| Not available (404) | "This meeting workspace isn't available." and a link to My Bookings. The same for a booking that is not mine and one that does not exist |
| Session ended (401) | The existing sign-in redirect |
| Empty workspace | The four panels with their empty lines and add fields; the cursor starts in "Add a topic" for an upcoming meeting and in Notes once it has started |
| Cancelled booking | A notice: "This booking was cancelled. The workspace is kept; you can still update action items." Add fields and edit controls for agenda, notes and decisions are absent |
| My Actions, nothing assigned | "Nothing is assigned to you." / "You haven't assigned anything to anyone." |

### 8.6 Keyboard and assistive technology

- Every control is reachable in reading order; the section buttons on the phone are a
  group of pressed-state buttons, as on My Bookings.
- Each panel is a labelled region. Lists are real lists. Checkboxes carry the item's
  text as their name.
- After adding, focus stays in the add field. After deleting, focus moves to the next
  item, or to the add field.
- Failures are announced; routine autosaves are not.
- Automated tests can check roles, names and focus in jsdom. They cannot show how a
  screen reader or a phone browser behaves; that needs the manual pass on 3 January and
  will be reported as done or not done.

## 9. Unresolved risks

1. **Same-name employees.** The lookup returns names only, so two people with one name
   cannot be told apart, and an item could go to the wrong one. Showing an email would
   break decision 2. Not solved; rare at this office's size, and the booker sees the
   chosen name on the item.
2. **The lookup can be walked.** Two-letter searches of eight results each can, with
   patience, list every active employee's name. A per-employee limit (section 5.3)
   slows this; at this office's size it does not prevent it.
3. **A crashed tab or a lost device.** Unsaved notes are held in memory only, so a
   crash can lose the last second or two of typing. Leaving the page deliberately is
   guarded (section 8.1).
4. **Action text is the booker's responsibility.** Whatever is typed into an action is
   shown to its assignee. The interface says so; it cannot check the content.
5. **Migration numbering and production.** 0013 here; FS-7 stage B also assumed 0013.
   The production migration helper stops at 0012 (FS-10). Neither blocks the sprint.
6. **Documentation on PR #8** is still not merged; the technical documents it changes
   are not touched by this work until the two can be reconciled.
7. **Retention.** Workspace content is kept as long as the booking, which is
   indefinitely. The booker can empty a workspace; there is no bulk removal.
