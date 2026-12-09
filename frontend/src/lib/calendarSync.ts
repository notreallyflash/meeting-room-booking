import type { CalendarSyncStatus } from '../api/types'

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
      ? 'The event could not be removed from Google Calendar. Open the booking to try again.'
      : 'Google Calendar could not be updated. Open the booking to try again.'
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

/** The short state shown on a booking's details, or null when it is not shown. */
export function calendarSyncLabel(status: CalendarSyncStatus | null | undefined): string | null {
  switch (status) {
    case 'synced':
      return 'Up to date'
    case 'pending':
      return 'Updating… (retried automatically)'
    case 'failed':
      return 'Not updated'
    default:
      return null // sync off, or nothing recorded
  }
}
