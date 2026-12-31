# Meeting Workspace: quality and release-readiness review

**Status: the feature is on `feat/atrium-meeting-workspace`. It is not merged, not
deployed and not available in production.** This review was carried out on 2026-12-31
(the sprint's final phase). It records what was checked, what was found and fixed, what
was not tested, and what stands between this branch and a release.

## 1. State when the review began

| Check | Result |
|---|---|
| Branch and commit | `feat/atrium-meeting-workspace` at `29949bd`, working tree clean |
| Remote | `origin/feat/atrium-meeting-workspace` at the same commit |
| Other worktrees | `atrium` (`46d429b`, one untracked folder), `atrium-next` (`43a7e51`), `atrium-roadmap` (`2b74450`): unchanged and not touched |
| PR #8 | Open at `2b744506`, not merged; its CI run of 2026-12-31 succeeded |
| CI for the feature commit | **None.** The workflow runs for pull requests to, and pushes to, `deploy/render-neon-brevo`, or when started by hand. No run exists for any commit of this branch |
| Local services | None running |

**Dates.** The workstation clock (Arab Standard Time, UTC+03:00) and every commit on the
branch say 2026-12-31. The implementation notes and the migration file said 2027-01-02,
which was the sprint's label for the phase, not the date. Both are corrected, and the
migration file is renamed from `20270102_1000_…` to `20261231_2100_0013_meeting_workspaces.py`
to follow the repository's convention (file name and `Create Date` are the creation time).
`revision = "0013"` and `down_revision = "0012"` are unchanged. No history was rewritten.
The discovery brief's plan still names 1 to 3 January as the planned days; that is the
plan as written, and all of it was in fact carried out on 2026-12-31.

## 2. Security review

The backend was read in full by a separate reviewer that was given the code and the
intended rules, not the earlier conclusions. Its findings were then checked here; each
fix has a regression test that failed before the fix.

**No high or medium finding.** Access is enforced in the API, in SQL predicates, and does
not depend on the page.

### Fixed

| # | Finding | Fix |
|---|---|---|
| 1 | A control character in the search query (a NUL byte above all) passed validation, was counted against the caller's search limit, then failed inside PostgreSQL: a 500, with the query text in the error log | Refused with the ordinary 422 before anything is counted or queried |
| 2 | An assignee's status change was committed and the item read back afterwards. If the booker reassigned or deleted it in between, the assignee got a 500 for a change that had been saved | Read back before committing; if the item is no longer theirs, 404 and nothing is kept |
| 3 | Deleting an item did not take the lock that reordering the agenda holds, so a reorder could find a row it had just read gone (a 500; nothing corrupted) | Delete takes the same lock |

### Confirmed correct

- **Booker only.** All six `/workspace` routes resolve the booking with one query on both
  the booking id and the caller's id. There is no role branch, so an administrator gets
  nothing extra. A booking that is not the caller's and one that does not exist give the
  same status and body (`404 Booking not found`), also for invalid bodies, which are
  refused before the booking is looked at.
- **Assignee only.** The list filters on the caller as current assignee. The status
  change is a single UPDATE with the assignee in its WHERE clause, so reassignment
  revokes access atomically. Unknown, someone else's and reassigned-away items give the
  same 404. Assignee routes never query the notes.
- **Inactive employees** cannot authenticate at all; their items stay visible to the
  booker. A new assignee must be active and able to sign in.
- **Notes versions.** Saves on the same base version are serialised by a row lock; the
  second gets 409 unless its text is identical. Reads create nothing; refused requests
  leave nothing behind.
- **Item ids.** Changes and deletes are always scoped to the booking.
- **Logs, audit, calendar, email.** The feature has no log call. No administrator, audit,
  calendar or email code refers to the workspace tables. Workspace text travels in
  request bodies only.
- **Cross-site requests.** The new routes sit behind the same origin check and cookie
  settings as the booking routes.
- **Search limit.** Counted before the query runs, in one atomic statement on the shared
  `login_throttles` table, under a key of its own per employee: it holds across sessions,
  processes and restarts. Refusal is `429` with `Retry-After` set to the seconds left in
  the window. Wildcards are escaped; the query is a bound parameter.

### Accepted, and why

| # | Residual risk | Assessment |
|---|---|---|
| A | **Names can still be collected through the search.** 40 searches of up to 8 names per window: a small office can be listed within one or two windows by walking two-letter prefixes. The limit is per employee, so several accounts add up. A colleague missing from the results is thereby known to be deactivated or without a password | Accepted with the feature. Colleagues' names already appear on the room schedule. Not weakened or widened in this review |
| B | The window is the sign-in throttle's (`LOGIN_RATE_WINDOW_SECONDS`, 15 minutes by default). Changing that setting changes the search window too | Document for operators; a separate setting is a small follow-up |
| C | The search text is in the URL, so name fragments appear in the server's access log | Fragments of names, not workspace content. Using POST would remove it; not done |
| D | **Creating an item reveals whether an item id is in use anywhere.** Item ids are chosen by the client and are unique across all workspaces, so a create with an id that exists elsewhere is refused (409). Guessing a random id is not practical; the realistic case is a former assignee, who saw the id of their item and can later learn whether it still exists. No text is revealed and nothing can be changed | Low. Closing it means deriving the stored id from the booking, a change to the contract between page and API. Recommended as a follow-up before wide use, not a blocker for review |
| E | Any employee can assign up to 100 action items per booking to any active colleague, who can mark them done but not remove them | A property of the design (no notifications are sent). Worth an owner decision if misuse is a concern |
| F | Each action list returns at most 200 items | Far above expected use; items beyond it remain reachable |

### Not exercised

Concurrency is covered by reading the code and by two new tests (a held lock, and
simultaneous reorder and delete). There is no load test and no test of two simultaneous
note saves from real separate processes.

## 3. Notes: what can and cannot be lost

| Situation | Behaviour now | How checked |
|---|---|---|
| Session ends during a save | The page goes to sign-in, which says the unsaved notes are kept while the page stays open. The text is held in the page's memory only, is not shown, and is put back and saved when the **same** employee signs in. If the notes changed elsewhere meanwhile, it becomes a choice, not an overwrite | Automated; and by hand in Chrome (sessions deleted in the local database mid-typing) |
| A different employee signs in, or the employee logs out, or leaves without saving | The held text is discarded | Automated |
| Network lost during a save | "Notes not saved. Your text is still here."; retried after 5, 15 and 30 seconds, when the browser reports the network back, on any further typing, and on Try again | Automated; by hand in Chrome with the server stopped |
| Server unavailable, repeatedly | Stays "Not saved" for as long as it is not saved; never shows "Saved" | Automated |
| Another tab saved a newer version | Refused by the server; "Keep my version" or "Load the other version" | Automated |
| Refresh or close with unsaved notes | The browser asks first | Automated (the event); by hand in Chrome |
| Navigation inside Atrium, including Back | Held until saved; if it cannot be saved, a dialog offers to stay or to leave without saving | Automated; by hand in Chrome |
| Typing without a pause | Saved at least every ten seconds (previously only after a pause) | Automated |
| Tab hidden or phone locked | Saved at once, with a request allowed to finish after the page is gone (for notes up to 10,000 characters) | Automated; **not** verified on a real phone |

**What can still be lost.** A tab crash, a forced close, power loss, or closing the tab
despite the browser's warning loses whatever was typed since the last save: at most ten
seconds of typing, usually under two. A reload after the session has ended loses the held
text. This cannot be removed without keeping private notes in browser storage, which is
deliberately not done: nothing in this feature writes to `localStorage` or
`sessionStorage`, and the tests assert it.

## 4. Responsive and accessibility review

Carried out in desktop Chrome on the running application, with measurements taken by
script inside frames of each width. **No physical phone or tablet and no screen reader
was used.** [PHONE_TEST_CHECKLIST.md](PHONE_TEST_CHECKLIST.md) lists what a person needs
to check.

| Area | Result |
|---|---|
| 320, 360, 390 px (phone) | No sideways scrolling; no control outside the screen; every control at least 44 px in both directions; one section at a time; notes text 16 px |
| 768 px (tablet) | No sideways scrolling; single column. Controls use the desktop sizes (32 to 40 px), as everywhere in Atrium from 640 px: above the 24 px minimum of WCAG 2.2 AA, below the 44 px used on phones. Not changed here, because it is an application-wide convention |
| Desktop | Two columns from 1024 px |
| Headings and landmarks | One `h1` (the meeting title), an `h2` per section; header, main navigation, main, and a named region per section |
| Names and labels | Every control on the workspace has an accessible name; none relies on a placeholder |
| Keyboard | Agenda add, rename, reorder (Alt+arrows) and delete; notes; decision; owner search with arrow keys, Enter and Escape; add action: all done without a mouse |
| Colour contrast | No text on the workspace below 4.5:1 (computed from the rendered colours) |
| Autosave announcements | A polite live region speaks "Notes saved at …" only for a save that was asked for or a recovery; failures and conflicts are alerts. Checked in the page structure and tests, **not heard through a screen reader** |
| Errors | Failed saves and refused changes are `role="alert"` beside the thing that failed, in words |

### Defects found and fixed

| Defect | Fix |
|---|---|
| The notes field showed no focus indicator for keyboard users (the application's outline had been switched off on it) | Outline restored |
| After choosing an owner with the keyboard, focus fell to the top of the page | Focus moves to the "Change owner" control |
| At 320 px the section names and their counts ran into each other | Counts are hidden below 360 px |

### Left as it is

- The due date is the browser's own date control, which has several tab stops and looks
  different in each browser.
- Enter adds an action from its text field, but not from the date control; the button
  always does.

## 5. Validation of the final code

Run on the final code of this review (commit `77da685`; only documents were added after
it), one suite at a time, on the workstation with a disposable local PostgreSQL 18.

| Check | Result | Exit code |
|---|---|---|
| Backend, whole suite | 1,693 passed, 1 skipped (a skip that predates this feature), 0 failed, in 14 min 54 s | 0 |
| of which the workspace API and migration tests | 91 passed | 0 |
| Frontend, whole suite, one file at a time | 532 passed, 0 failed, in 26 files | 0 |
| Ruff check | No findings | 0 |
| Ruff format check | 107 files formatted | 0 |
| ESLint | No findings | 0 |
| TypeScript build (`tsc -b`) | No errors | 0 |
| Frontend production build | Built | 0 |
| Tables and links in the seven documents of this work | No problems | 0 |
| `alembic check` at head | No difference between models and migrations | 0 |

**Frontend runs that failed, and why.** Four earlier runs of the frontend suite on the
same code failed: 51, then a different set, then 17 tests with the default parallel
workers and with three workers, and 1 test in a first one-file-at-a-time run. Nearly all
were five-second timeouts in files this work did not touch, and a different set each
time. The workstation was on battery with its processor held at 1.3 GHz and another
application using more than a core, so each test took four to five times as long as the
day before. The one test that failed in the first sequential run passed three times out
of three on its own, and the next complete sequential run passed all 532. This is
recorded because a suite that only passes when run gently is worth knowing about: several
existing tests wait at most one second for the page and are sensitive to a slow machine.
The authoritative run will be CI on a pull request.

**Migration, by hand, on a fresh throwaway database:**

| Step | Result |
|---|---|
| `alembic upgrade 0012` | At `0012`; no `meeting_` table exists |
| `alembic upgrade head` | "Running upgrade 0012 -> 0013"; `0013 (head)`; `meeting_items` and `meeting_workspaces` exist |
| Insert an employee, a booking and a workspace row, then `alembic downgrade 0012` | "Refusing to downgrade 0013: it would lose 1 meeting workspace(s) and 0 item(s). Nothing was changed."; exit code 1; still at `0013`; the row is intact |
| Delete that booking | Refused by the foreign key |

The migration tests cover the same path with existing bookings in place, and confirm that
no existing row changes.

**Existing behaviour.** No existing test file was removed. Outside the new test files,
five existing files changed across the whole feature: the three expectation updates and
two test helpers described in the implementation notes. The booking, cancellation,
availability, authentication, registration, administrator and calendar-sync tests are
part of the totals above and all pass.

**CI.** No GitHub check has run on any commit of this branch, so no CI result is claimed
for it. The workflow can be started by hand for a branch; that was not done, because it
was not asked for.

## 6. The path to production: assessment

**This branch must not be deployed as it stands, and the blocker is procedural, not a
defect in the code.**

What the repository says today (`DEPLOYMENT.md`, section 5):

- Production is at revision `0012`, migrated on 2026-12-12 with a reviewed helper that
  the owner ran.
- "`production`, from any other starting state, or to any revision after 0012: **No
  reviewed procedure exists.** The helper stops at anything but 0004."
- Render runs no migration on deploy, and the API does not check the revision at
  start-up. Deployment is by hand only.

What that means for `0013`:

1. **Order.** The code in this branch reads `meeting_workspaces` when it lists or shows a
   booking of the signed-in employee (`has_workspace`). Deployed onto a database still at
   `0012`, My Bookings and booking details would fail. The migration has to come first.
2. **Compatibility in the other direction is favourable but unproven.** `0013` only adds
   two tables; it changes no existing table, row or constraint. The code deployed today
   should therefore keep working on a `0013` database. That is an argument from reading
   the migration, not a test.
3. **Rollback.** The downgrade refuses to run while either table has a row, so that it
   cannot destroy notes. After the feature has been used, going back means restoring
   from a backup branch or deciding to discard workspace data explicitly.
4. **Operator tooling** already accepts `0013` (this branch). The administrator procedure
   in `DEPLOYMENT.md` section 12 expects to read `0012` and needs its expected value
   revised in the same release.

Decisions and reviews needed, in order. None of them was taken or drafted as a procedure
here:

| # | Needed | Who |
|---|---|---|
| 1 | Decide that the Meeting Workspace is to be released at all, and when | Owner |
| 2 | Decide how `0012 → 0013` is applied to Neon: extend the reviewed helper, or write a new reviewed procedure. Either is new work that must be written, reviewed and rehearsed | Owner, then engineering |
| 3 | A rehearsal on a Neon branch made from production, by the owner | Owner |
| 4 | A backup branch before the production migration, and a written rollback rule given point 3 above | Owner |
| 5 | Agree the deployment order (migrate, then deploy) and whether the service is suspended in between, as it was for `0012` | Owner |
| 6 | Resolve the migration number with FS-7 Stage B if that is built first | Engineering |

## 7. Documentation still to reconcile

PR #8 is a documentation-only pull request and stays separate; this work did not merge
or modify it. PR #8 changes `README.md`, `DEPLOYMENT.md` and most files under `docs/`,
including the three technical documents below. This branch edited none of them. After
PR #8 is merged, this branch needs those changes brought in and then the following
additions, in one reviewed step:

| Document | What to add |
|---|---|
| `docs/API_REFERENCE.md` | The ten routes in [IMPLEMENTATION_NOTES.md](IMPLEMENTATION_NOTES.md) section 1 with their bodies, answers and errors (404 parity, 409 on a stale notes version or a cancelled booking, 422 for an assignee who cannot be chosen, 429 with `Retry-After` on search); the `has_workspace` field on own bookings; the limits (20,000 characters of notes, 500 per item, 100 items per kind, 8 results, 40 searches per window) |
| `docs/ARCHITECTURE.md` | The `meetings` service and router; the ownership rule and where it is enforced; optimistic versioning of notes; client-chosen item ids; the search throttle's use of `login_throttles`; on the frontend, the data router, the navigation hold, autosave and the in-memory draft kept across a sign-in |
| `docs/OPERATIONS_RUNBOOK.md` | Revision `0013` and what it adds; that the downgrade refuses while workspace rows exist; that the operator scripts accept `0013`; that `login_throttles` now also holds search counters; that workspace content must never be pasted into tickets or logs; what "notes not saved" reports from users mean |
| `docs/DATA_MODEL.md` | The two tables, their constraints and indexes, and the RESTRICT foreign keys |
| `DEPLOYMENT.md` | Nothing until the decisions in section 6 are taken; then the reviewed procedure and the revised expected revision in section 12 |
| `docs/ATRIUM_MASTER_ROADMAP.md`, `docs/FUTURE_SCOPE_AND_IMPROVEMENT_PLAN.md` | Not to be rewritten to show this as done; a status line when it is actually released |

## 8. Assessment: opening an implementation pull request

**GO for opening a pull request for review. NO-GO for merging or deploying.**

Why GO for review:

- Every defect found in this review is fixed, each with a regression test; no known
  defect is open.
- The security review found nothing high or medium, and access is enforced in the API.
- Both full suites, the linters, the type check and the build pass on the final code.
- The notes field no longer has a known way to appear saved when it is not.

What the pull request must make clear, and what must happen before it is merged:

1. **Its base.** This branch is built on `feat/atrium-ux-foundations`, which is 12
   commits ahead of `deploy/render-neon-brevo` and has no pull request of its own. A
   pull request to the deployment branch would carry those 12 commits as well. Either
   that branch is reviewed and merged first, or the pull request states plainly that it
   contains both. CI runs only for pull requests to the deployment branch.
2. **CI must pass on the exact commit.** None has run yet.
3. **PR #8 first, then the documentation reconciliation** in section 7.
4. **A person checks a real phone and a screen reader** ([PHONE_TEST_CHECKLIST.md](PHONE_TEST_CHECKLIST.md)).
5. **The migration decisions in section 6.** Merging to the deployment branch does not
   deploy by itself (deployment is manual), but the code must not be deployed before
   production is at `0013`, and no reviewed way to get there exists yet. This is the
   release blocker.
6. Owner decisions on the accepted risks in section 2 (A, D and E in particular).
