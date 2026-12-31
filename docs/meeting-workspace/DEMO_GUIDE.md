# Meeting Workspace: demonstration guide

A walkthrough on your own machine with throwaway data. It uses no production account, sends
no email and creates no calendar event: Google Calendar sync and registration are off
unless configured, and nothing here configures them.

**Rehearsed on 2026-12-31** in desktop Chrome against a local server and a disposable
PostgreSQL database, on the branch `feat/atrium-meeting-workspace`. Steps 2 to 8, 10a
(through the API as the assignee) and 10b, and the first two optional rows, were carried
out by hand in the browser and gave the results written here. Three things were not
clicked through by hand and rest on the automated tests instead: step 1 (the rehearsal
created the booking through the API; the booking dialog is unchanged by this feature),
step 9, and the two-tab conflict in the optional table.

## Before you start

1. Check out `feat/atrium-meeting-workspace` in its own folder
   (`C:\Users\HP\Projects\atrium-meeting-workspace` already is).
2. Follow the README, "Run locally", steps 1 to 4, **against a local development
   database only**. Step 3 runs `alembic upgrade head`, which now ends at revision `0013`.
3. Seed the three test employees (README, step 3). You choose one password for all three:

   | Role in the demo | Name | Email |
   |---|---|---|
   | Booker | Test Employee One | `employee1@example.com` |
   | Assignee | Test Employee Two | `employee2@example.com` |
   | Administrator | Test Employee Three | `employee3@example.com` |

4. Make the third employee an Office Administrator, on the local database:

   ```powershell
   cd backend
   .\.venv\Scripts\python.exe scripts\admin_role.py grant --email employee3@example.com --reason "Local demonstration" --apply
   ```

   Expected: `DONE  role employee -> admin, with one audit entry.` The script refuses
   anything that is not a local database.
5. Start the backend and the frontend (README, step 5) and open http://localhost:5173.

Use two browser windows if you can: an ordinary one for the booker and a private
(incognito) one for the others, so that you do not have to sign out between steps.

## The walkthrough

| # | Do this | Expected result |
|---|---|---|
| 1 | Sign in as **Test Employee One**. On Room Schedule, book the room for tomorrow, 10:00 to 11:00, titled "Quarterly planning". | The booking appears on the schedule and under My Bookings. |
| 2 | My Bookings → press the booking → **Prepare meeting**. | The workspace opens: title, date, time, room, "Upcoming", and the line "Only you can see this workspace. Someone you assign an action to sees that action only." All four sections are empty. The cursor is in "Add a topic". Nothing has been saved yet. |
| 3 | Type `Budget`, Enter. Type `Hiring plan`, Enter. Press the down arrow beside Budget (or focus the topic and press Alt+Down). | Two topics, "0 of 2 discussed". After the move, Hiring plan is first. Tick one: "1 of 2 discussed". |
| 4 | Click in Notes and type a sentence. Stop typing. | The corner says "Unsaved changes", then within two seconds "Saved at HH:MM". There is no Save button. Ctrl+S saves at once. |
| 5 | In Decisions, type `Keep the budget as planned`, Enter. | The decision appears with "Recorded" and the time. |
| 6 | In Action items: type `Send the minutes`; in Owner type `test`; choose **Test Employee Two**; press **Add and assign to Test Employee Two**. | Before one letter is typed in Owner, only "Me" is offered. After two letters, up to eight names appear: names only. Once chosen, a notice reads "Test Employee Two will see this action and the meeting's title, date, room and your name. Nothing else from this workspace." The action is listed as "1 open" with the owner's name. |
| 7 | In the private window, sign in as **Test Employee Two** and open **My Actions**. | The tab shows a count of 1. One row: "Send the minutes", "From Quarterly planning, (date), Classroom, booked by Test Employee One". No link to the meeting. No notes, agenda or decision anywhere. |
| 8 | Tick the checkbox on that row. | The row is struck through and says "Done". The count on the tab disappears. |
| 9 | Back in the first window (Test Employee One), reload the workspace, or open My Actions → Assigned by me. | The action shows "Done". Under "Assigned by me" it is listed with the owner's name, "Done", and an "Open meeting" link. |
| 10a | As **Test Employee Two**, paste the workspace address from the first window (`/bookings/…/meeting`) into the private window. | "This meeting workspace isn't available. It may not exist, or it belongs to a booking that isn't yours." The same screen appears for an address that was never a booking. |
| 10b | Sign out, sign in as **Test Employee Three** (the administrator), and paste the same address. | The same "isn't available" screen. Under **Admin**, the booking is listed (title, time, booker) with no notes, agenda, decisions or action items; the audit log holds only the role grant. |

## Optional: what happens when saving is not possible

| Do this | Expected result |
|---|---|
| With the workspace open, stop the backend (Ctrl+C in its terminal). Type in Notes, then click Room Schedule. | A red notice: "Notes not saved. Your text is still here." Leaving is held by a dialog, "Your notes are not saved", with "Stay on this page" and "Leave without saving". The browser's Back button is held in the same way; closing or reloading the tab makes the browser ask first. |
| Start the backend again and wait, or press Try again. | The notes are saved and the corner says "Saved at HH:MM". |
| Open the same workspace in two tabs. Type and let it save in the first; then type in the second. | The second tab says the notes were changed in another tab and offers "Keep my version" and "Load the other version". Nothing is overwritten until you choose. |

## Afterwards

Stop both terminals (Ctrl+C). The local database can be kept or dropped; it holds test
data only.

## What this demonstration does not show

It is a local run of an unmerged branch. It says nothing about production, where the
database is at revision `0012` and this feature is not installed
(see [RELEASE_READINESS_REVIEW.md](RELEASE_READINESS_REVIEW.md), section 6).
