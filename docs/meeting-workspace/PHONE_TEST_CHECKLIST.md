# Meeting Workspace: checklist for a real phone

**Why this exists.** The phone layout was checked at 320, 360 and 390 px in frames inside
desktop Chrome, and no screen reader was used. Neither is the same as a phone in a hand.
These checks need a person; none of them has been done.

Setup: run the app locally ([DEMO_GUIDE.md](DEMO_GUIDE.md)), and open it on the phone over
the same network. The local configuration accepts the app only at a `localhost` address, so use
the phone's browser through a USB port-forward (Chrome: `chrome://inspect` → Port
forwarding, 5173 → `localhost:5173`) rather than the computer's network address.

Record the phone, its browser and the result beside each line.

| # | Check | Pass if |
|---|---|---|
| 1 | Open a workspace in portrait | Nothing scrolls sideways; the four section buttons fit on one line |
| 2 | Tap each of Agenda, Notes, Decisions, Actions | One section shows at a time; the pressed one is obvious |
| 3 | Tap the Notes field | The page does not zoom in; the keyboard does not cover the line being typed |
| 4 | Type three lines in Notes, then tap Agenda | The Notes button shows "(unsaved)" or "(saving)" and then nothing; returning to Notes shows every character |
| 5 | Add two agenda topics with the keyboard's Enter/Go key | Each is added and the field stays ready for the next |
| 6 | Tick a topic, move one up, delete one | Each control is easy to hit with a thumb, and delete asks before it deletes |
| 7 | Actions → type an action, type two letters in Owner | Names appear below the field, are not hidden by the keyboard, and one tap chooses |
| 8 | Read the sharing notice and press "Add and assign to …" | The notice is fully visible above the button; the button is not under the bottom bar |
| 9 | Lock the phone for a minute while notes are unsaved, unlock | The notes are there, and the corner reads "Saved at …" shortly after |
| 10 | Turn on aeroplane mode, type in Notes, tap another tab in the bottom bar | "Notes not saved" appears and leaving is held by a dialog; turning the network back on saves without pressing anything |
| 11 | My Actions as the assignee | The row is readable, the checkbox is easy to hit, overdue is written in words |
| 12 | Rotate to landscape on the Notes section | The section buttons do not cover the field (they stop sticking on short screens) |
| 13 | With VoiceOver (iPhone) or TalkBack (Android) on: move through the workspace | Each section is announced by its heading; every control has a spoken name; "Notes saved at …" is spoken after Ctrl+S or a recovery, and "Notes not saved" when a save fails |
| 14 | With the screen reader on: choose an owner | The list is announced as it opens, each name is read, and focus is on "Change owner" afterwards |
| 15 | Phone text size at its largest setting | Text is not cut off and controls do not overlap |
