import type { CalendarSyncStatus } from '../../api/types'
import { adminCalendarSyncMark } from '../../lib/calendarSync'
import { Icon } from '../ui/Icon'

interface CalendarSyncBadgeProps {
  status: CalendarSyncStatus | null | undefined
  /** The booking is cancelled: its event should be gone, so a failure means it was not removed. */
  cancelled: boolean
}

/**
 * Where a booking's Google Calendar event stands, for the administrators' list: shown
 * only while it is still being updated or has failed. Words and an icon, never colour
 * alone, in the tones the confirmations use (clock and neutral for "still working",
 * amber for "needs someone"). The label stays on one line; the badge itself wraps
 * under its neighbours on a narrow screen.
 */
export function CalendarSyncBadge({ status, cancelled }: CalendarSyncBadgeProps) {
  const mark = adminCalendarSyncMark(status, cancelled)
  if (!mark) return null
  return (
    <span
      data-calendar-sync={status}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${
        mark.tone === 'warning'
          ? 'border-warning/40 bg-warning-soft text-warning'
          : 'border-line-strong bg-surface text-ink-secondary'
      }`}
    >
      <Icon name={mark.tone === 'warning' ? 'info' : 'clock'} size={12} />
      {mark.label}
    </span>
  )
}
