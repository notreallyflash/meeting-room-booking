# Atrium Meeting Workspace: implementation notes

**Status: implemented on the feature branch `feat/atrium-meeting-workspace`. Not merged,
not deployed, not available in production.** The later review, with its fixes, the
current test counts and the release assessment, is in
[RELEASE_READINESS_REVIEW.md](RELEASE_READINESS_REVIEW.md); the counts in section 5 below
are those of the first build. Nothing here has run against the production
database, Google Calendar or the email provider.

This records what was built on 2026-12-31 (the sprint's implementation phase), where it differs from
[the design](DESIGN_AND_PERMISSIONS.md) and [the prototype](prototype/meeting-workspace.html),
what was and was not tested, and what is still open.

## 1. What exists

| Part | Where |
|---|---|
| Migration `0013` (after `0012`): `meeting_workspaces`, `meeting_items` | `backend/alembic/versions/20261231_2100_0013_meeting_workspaces.py` |
| Models and limits | `backend/app/models.py` |
| Rules (who may do what, versions, assignees, search) | `backend/app/meetings.py` |
| Routes | `backend/app/api/meetings.py` |
| Search throttle | `backend/app/auth/throttle.py` (`reserve_employee_search`) |
| Operator scripts taught revision `0013` | `backend/scripts/admin_role.py`, `backend/scripts/calendar_sync_retry.py` (and through it `calendar_sync_status.py`) |
| `has_workspace` on my own bookings | `backend/app/api/bookings.py` |
| Workspace page, panels, notes autosave | `frontend/src/pages/MeetingWorkspacePage.tsx`, `frontend/src/components/meeting/` |
| My Actions page | `frontend/src/pages/MyActionsPage.tsx` |
| Client calls and types | `frontend/src/api/meetings.ts`, `frontend/src/api/types.ts` |

### Routes (all under `/api/v1`, all require a signed-in employee)

| Route | For | Answer |
|---|---|---|
| `GET /bookings/{id}/workspace` | Booker | The whole workspace. Creates nothing |
| `PUT /bookings/{id}/workspace/notes` | Booker | `{notes_version, notes_saved_at}`; 409 if the version is stale or the booking is cancelled |
| `POST /bookings/{id}/workspace/items` | Booker | 201, or 200 when the same id was already saved |
| `PATCH /bookings/{id}/workspace/items/{item_id}` | Booker | The item |
| `DELETE /bookings/{id}/workspace/items/{item_id}` | Booker | 204, also when it is already gone |
| `PUT /bookings/{id}/workspace/agenda-order` | Booker | 204; 409 if the agenda changed meanwhile |
| `GET /action-items/assigned-to-me` | Assignee | My items, each with the meeting's title, date, room and booker's name |
| `PATCH /action-items/{item_id}/status` | Assignee | Open or done, nothing else |
| `GET /action-items/assigned-by-me` | Booker | Items in my workspaces that someone else owns |
| `GET /employees/search?q=` | Anyone signed in | At most eight `{id, name}` |

Anyone who is not the booker, administrators included, gets `404 Booking not found` from
every `/workspace` route: the same status and body as for a booking that does not exist.
There is no administrator route, and no directory route.

## 2. Differences from the design and the prototype

| Design or prototype | Built | Why |
|---|---|---|
| Item actions behind a "more" menu | Rename by pressing the text; an inline Edit form on action items | Fewer steps, and no menu to manage with a keyboard |
| Delete with an Undo message | Two presses in place: Delete, then Delete or Keep | Undo would need a way to restore a deleted row with its id and position; a confirmation needs none |
| Name results in a floating list | Results in the flow of the page, under the field | In real Chrome the floating list was cut off by the panel edge and covered the Add button. jsdom did not show this |
| Notes version starts at 1 | Starts at 0 and is raised by each save; `notes_saved_at` added | A workspace created by adding an agenda topic has no saved notes yet; 0 says so, and "Saved at" needs a time |
| Search limit 30 per window | 40 | One name costs one to three searches; 40 allows roughly fifteen assignments in fifteen minutes |
| One message for unknown, inactive and malformed assignee ids | Unknown, inactive and password-less get the same 422; an id that is not a UUID is an ordinary validation error | A malformed id says nothing about any account |
| Assignee sees the meeting's date and time | Date only | The owner's decision lists title, date, room and booker's name |
| A link to the workspace on each My Bookings row | A "Meeting notes" mark on the row; the link is in the booking's details | A row is one button, and a link inside a button is invalid |
| `BrowserRouter` | A data router (`createBrowserRouter`) wrapping the same routes | `useBlocker`, which holds navigation while notes are unsaved, only works in a data router |
| Phone tab labels "Schedule", "My Bookings" | "Schedule", "Bookings", "Actions" (full names kept for screen readers) | Four tabs for an administrator do not fit otherwise. One existing test's expected labels were updated to match |
| Paste several lines to add several topics | Not built | Kept out to keep the first version small |
| "Won't do" | Booker only; the assignee sees it and cannot change it | Only the booker may close someone's task |

## 3. Notes: what protects the text

- Saved 1.5 s after typing stops (and at least every ten seconds of unbroken typing),
  when the field loses focus, on Ctrl+S or Cmd+S, when the tab is hidden, and before
  leaving the page. Each save carries the version it was based on.
- A failed save keeps the text on screen and in memory, says "Notes not saved", retries
  after 5, 15 and 30 seconds and when the network returns, and offers "Try again".
  Typing can continue.
- If the session ends with notes unsaved, they are held in the page's memory (never in
  browser storage, never shown on the sign-in screen) for up to an hour and put back
  when the same employee signs in again in that tab. Anyone else signing in, a logout,
  or closing or reloading the tab discards them.
- A save based on an old version is refused by the server (409). The page then shows
  that the notes changed elsewhere and offers "Keep my version" or "Load the other
  version"; nothing is overwritten until one is chosen.
- A repeated save (answer lost, sent again) is accepted once: the same text at the next
  version returns the saved state instead of a conflict.
- Leaving the page inside Atrium (links, Back) is held by the router until the notes are
  saved. If they cannot be saved, a dialog offers "Stay on this page" or "Leave without
  saving". Closing or reloading the tab triggers the browser's own prompt.

## 4. Search and the enumeration risk

Controls on `GET /employees/search`: a session is required; at least two letters or
digits; matching is by the start of a word in the name only (never email); at most eight
results, with no count of how many more matched; inactive employees and accounts that
cannot sign in are left out; only `id` and `name` are returned; 40 searches per employee
per window (15 minutes by default), counted in the existing `login_throttles` table, then
429 with `Retry-After`.

**What this does not prevent.** A signed-in employee who works at it can still collect
most colleagues' names: 40 two-letter prefixes every 15 minutes, eight names each. The
controls make it slow and visible in the database, not impossible. Names of colleagues
are already visible on the room schedule to every employee, so this exposes ids and the
names of people who have never booked, nothing else. The throttle is per employee, not
per network address, so several accounts add up. The wait before the page sends a search
is a courtesy to the server and is not counted as a control.

## 5. Testing

| What | Result |
|---|---|
| Backend, whole suite (PostgreSQL 18, disposable local database) | 1,686 passed, 1 skipped (a skip that was there before), 0 failed |
| Backend, new files | `tests/test_meeting_workspace_api.py`, `tests/test_meeting_workspace_migration.py` |
| Ruff check and format, ESLint, `tsc -b`, production build | Clean |
| Frontend, whole suite (Vitest, jsdom) | 522 passed, 0 failed, in 25 files |
| Frontend, new files | `src/test/meetingWorkspace.test.tsx` (32), `src/test/myActions.test.tsx` (10), `src/test/notesResilience.test.tsx` (10) |
| Real browser | Desktop Chrome against a local server and a throwaway database: open from a booking, add topics, search and assign, notes saved on leaving, leaving held (link and Back) with the server stopped, the browser's leave prompt, automatic save once the server returned, the assignee's My Actions and their 404 on the workspace |

**Not tested:** a real phone (the phone layout was checked in a 390 px frame inside
desktop Chrome: no sideways scrolling, 44 px targets), any screen reader, Safari or
Firefox, slow or flaky real networks, and two real devices editing at once (the conflict
path is covered by tests that change the stored version).

## 6. Known limitations

1. **Session ends while notes are unsaved.** The text is kept in the page's memory and
   restored after signing in again in the same tab (section 3). Reloading or closing
   that tab before signing in loses it: nothing about a signed-in person is kept in
   browser storage.
2. **Tab crash, forced close or power loss** loses what was typed since the last save:
   at most ten seconds of typing, usually under two. There is no local draft, for the
   same reason.
3. **Very large notes in multi-byte scripts.** The limit is 20,000 characters, and the
   server refuses bodies over 64 KiB; notes near the limit made mostly of four-byte
   characters could be refused. The page would say the save failed and keep the text.
4. **Two employees with the same name** look the same in the search. Only id and name are
   returned by decision; choosing the wrong one shows that person the action.
5. **No notification.** An assignee learns of an action from the count on the My Actions
   tab. No email is sent, by scope.
6. **Booking deletion is restricted** by the foreign key. Nothing in the product deletes
   bookings today (cancellation keeps the row); a future hard delete must decide what
   happens to the workspace.
7. **Downgrading migration 0013** is refused while either table has rows, so that it
   cannot silently destroy notes.
8. **Search enumeration**: see section 4.
9. **An item id in use anywhere is refused on create**, which tells a caller that the id
   exists. Practical only for a former assignee checking whether their old item still
   exists; no content is revealed. See the review, section 2, item D.
10. **Tablet widths use the desktop control sizes** (32 to 40 px), as the rest of Atrium
    does from 640 px.

## 7. Before this can reach production

- Production is at migration `0012`. `DEPLOYMENT.md` states that no reviewed procedure
  exists for taking production past `0012`, and its administrator procedure expects to
  read `0012`. Both need a reviewed update as part of a release; neither was changed here.
- The operator scripts refuse a database at a revision they do not know. They now accept
  `0013`, which changes none of the tables they use. The full test run found this: 19
  existing tests failed until the scripts were updated. One existing test that pinned
  the test database's revision to `0012` now expects `0013`.
- FS-7 Stage B, if it is built first, will also want the next migration number:
  whichever merges second must be renumbered. This is recorded in the migration's
  docstring.
- PR #8 (documentation) is still open. `docs/API_REFERENCE.md`, `docs/OPERATIONS_RUNBOOK.md`
  and `docs/ARCHITECTURE.md` were deliberately not edited here; the routes and tables
  above need adding to them once PR #8 is resolved.
- A check on a real phone and with a screen reader.
