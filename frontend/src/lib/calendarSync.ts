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
