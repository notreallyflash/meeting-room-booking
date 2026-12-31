import type { CalendarSyncStatus } from '../api/types'
import type { ToastTone } from '../components/ui/Toast'

/**
 * A sentence to add to a booking or cancellation confirmation when Google Calendar
 * has not caught up, or null when there is nothing to say (synced, sync off, unknown).
 */
export function calendarSyncNote(status: CalendarSyncStatus | null | undefined, cancelled = false): string | null {
  if (status === 'pending') {
    return 'Google Calendar is still being updated and will catch up automatically.'
  }
  if (status === 'failed') {
    return cancelled
      ? 'The event could not be removed from Google Calendar, so it is still there. Open the booking to try again.'
      : 'Google Calendar could not be updated: the booking is saved, but it is not in your calendar yet. Open the booking to try again.'
  }
  return null
}

/** A failed update still needs the employee: never shown as a success, and it stays until dismissed. */
export function calendarSyncTone(status: CalendarSyncStatus | null | undefined): ToastTone {
  return status === 'failed' ? 'warning' : 'success'
}

/**
 * After an Office Administrator cancels someone's booking: what the server reported about
 * the booking's Google Calendar event, as a sentence to add to "Cancelled ... for ...".
 * The booking is cancelled in every case; the event is a separate outcome, and it is only
 * ever called removed when the server says so (synced). null when there is nothing to
 * report: sync is off, or nothing was recorded.
 *
 * Unlike calendarSyncNote this never says "open the booking to try again": only the
 * booking's owner can do that, so a failure names them.
 */
export function officeCancellationNote(status: CalendarSyncStatus | null | undefined, owner: string): string | null {
  switch (status) {
    case 'synced':
      return 'Its Google Calendar event was removed.'
    case 'pending':
      return 'Its Google Calendar event has not been removed yet. Atrium keeps trying by itself.'
    case 'failed':
      return `Its Google Calendar event could not be removed, so it is still there. ${owner} can try again from the booking.`
    default:
      return null
  }
}

/** Removed (or nothing to remove): a success. Still trying: pending. Given up: a warning that stays. */
export function officeCancellationTone(status: CalendarSyncStatus | null | undefined): ToastTone {
  return status === 'failed' ? 'warning' : status === 'pending' ? 'pending' : 'success'
}

/**
 * The mark a booking carries in the administrators' list, or null for none. Only the two
 * states that may need someone: synced, sync off and nothing recorded show nothing.
 *
 * What failed follows from the booking itself, as it does on the server (a confirmed
 * booking's event must exist, a cancelled one's must be gone): for a confirmed booking
 * the event is not in the calendar; for a cancelled one it was not removed.
 */
export function adminCalendarSyncMark(
  status: CalendarSyncStatus | null | undefined,
  cancelled: boolean,
): { label: string; tone: 'pending' | 'warning' } | null {
  if (status === 'pending') return { label: 'Calendar updating', tone: 'pending' }
  if (status === 'failed') {
    return { label: cancelled ? 'Calendar event not removed' : 'Not in calendar', tone: 'warning' }
  }
  return null
}

/** The booking with the note, if any, after its confirmation. */
export function withCalendarSyncNote(
  confirmation: string,
  status: CalendarSyncStatus | null | undefined,
  cancelled = false,
): string {
  const note = calendarSyncNote(status, cancelled)
  return note ? `${confirmation} ${note}` : confirmation
}

/**
 * The short state shown on a booking's details, or null when it is not shown. A cancelled
 * booking's calendar work is removing its event, so its states say that.
 */
export function calendarSyncLabel(status: CalendarSyncStatus | null | undefined, cancelled = false): string | null {
  switch (status) {
    case 'synced':
      return cancelled ? 'Removed from your calendar' : 'In your calendar'
    case 'pending':
      return cancelled ? 'Removing from your calendar… (retried automatically)' : 'Updating… (retried automatically)'
    case 'failed':
      return cancelled ? 'Not removed: still in your calendar' : 'Not in your calendar yet'
    default:
      return null // sync off, or nothing recorded
  }
}
