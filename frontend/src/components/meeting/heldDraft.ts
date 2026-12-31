/**
 * Notes that could not be saved because the session ended, kept so they are not lost
 * while the employee signs in again.
 *
 * Kept in this page's memory only: never in localStorage, sessionStorage or anywhere
 * that outlives the tab. Closing or reloading the tab discards it. It is never shown
 * on the sign-in screen, and it is given back only to the same employee, for the same
 * booking, within the time below. Anyone else signing in, or a logout, discards it.
 */

export const HELD_DRAFT_MAX_AGE_MS = 60 * 60 * 1000

export interface HeldDraft {
  employeeId: string
  bookingId: string
  text: string
  /** The version of the notes the text was written over. */
  baseVersion: number
  heldAt: number
}

let held: HeldDraft | null = null

export function holdDraft(draft: Omit<HeldDraft, 'heldAt'>): void {
  held = { ...draft, heldAt: Date.now() }
}

function current(): HeldDraft | null {
  if (held && Date.now() - held.heldAt > HELD_DRAFT_MAX_AGE_MS) held = null
  return held
}

/** The draft held for this employee and booking, if there is one. It stays held. */
export function peekDraft(employeeId: string, bookingId: string): HeldDraft | null {
  const draft = current()
  return draft && draft.employeeId === employeeId && draft.bookingId === bookingId ? draft : null
}

/** Whether notes are being kept for whoever signs in next as the same employee. */
export function hasHeldDraft(): boolean {
  return current() !== null
}

export function dropDraft(): void {
  held = null
}

/** Someone signed in: a draft that belongs to anyone else is discarded. */
export function dropDraftUnlessFor(employeeId: string): void {
  if (held && held.employeeId !== employeeId) held = null
}
