import { useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { SESSION_KEY } from '../../api/auth'
import { useMyBookings } from '../../api/bookings'
import type { Employee } from '../../api/types'
import { addDays, formatDayShort, formatDuration, formatEndTime, formatTimeRange, minutesBetween, officeDay, today } from '../../lib/time'
import { fromOwnBooking, type BookingSummary } from '../bookings/summary'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'

interface NextBookingPanelProps {
  now: number
  /** The day the schedule is showing, YYYY-MM-DD. */
  shownDay: string
  onShowDay: (day: string) => void
  onOpen: (booking: BookingSummary) => void
}

const MONTH = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', month: 'short' })

function dayLabel(day: string): string {
  if (day === today()) return 'Today'
  if (day === addDays(today(), 1)) return 'Tomorrow'
  return formatDayShort(day)
}

/**
 * The signed-in employee's next booking, from the same "upcoming" list as
 * My Bookings (confirmed and not yet ended, soonest first), so it shares that
 * cache and refreshes whenever a booking is made or cancelled.
 */
export function NextBookingPanel({ now, shownDay, onShowDay, onOpen }: NextBookingPanelProps) {
  // The signed-in employee is read from the cache when needed rather than through
  // useSession(): subscribing here would add a second session observer, and a newly
  // mounted observer re-runs a failed session check on its own (React Query's
  // retryOnMount), which would interfere with the app's controlled identity checks.
  const queryClient = useQueryClient()
  const upcoming = useMyBookings('upcoming')
  const next = upcoming.data?.[0]

  function openDetails(booking: NonNullable<typeof next>) {
    const employee = queryClient.getQueryData<Employee | null>(SESSION_KEY)
    if (employee) onOpen(fromOwnBooking(booking, employee))
  }

  let body
  if (upcoming.isPending) {
    body = <p className="text-muted">Loading your next booking…</p>
  } else if (upcoming.isError) {
    body = (
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-muted">Your bookings could not be loaded.</p>
        <Button onClick={() => upcoming.refetch()} disabled={upcoming.isFetching}>
          Retry
        </Button>
      </div>
    )
  } else if (!next) {
    body = (
      <>
        {/* How to book is already said beside the timeline; no need to repeat it here. */}
        <p className="text-ink-secondary">No upcoming bookings.</p>
      </>
    )
  } else {
    const day = officeDay(next.start_at)
    const inProgress = Date.parse(next.start_at) <= now
    const [, , dayOfMonth] = day.split('-')
    body = (
      <>
        <div className="flex gap-4">
          {/* A calendar-leaf date: month over day number. */}
          <span
            aria-hidden="true"
            className="flex w-12 shrink-0 flex-col overflow-hidden rounded-lg border border-line text-center"
          >
            <span className="bg-accent py-0.5 text-[0.6875rem] font-semibold tracking-wide text-on-accent uppercase">
              {MONTH.format(new Date(`${day}T00:00:00Z`))}
            </span>
            <span className="py-1 text-lg leading-tight font-semibold">{Number(dayOfMonth)}</span>
          </span>
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-xs font-semibold text-accent">
              <Icon name="clock" size={14} />
              {inProgress ? `In progress · ends ${formatEndTime(next.end_at)}` : dayLabel(day)}
            </p>
            <p className="mt-1 line-clamp-2 font-semibold break-words">{next.title}</p>
            <p className="mt-0.5 text-ink-secondary">
              {formatTimeRange(next.start_at, next.end_at)}
              <span className="text-muted"> · {formatDuration(minutesBetween(next.start_at, next.end_at))}</span>
            </p>
          </div>
        </div>
        <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
          <Button onClick={() => openDetails(next)}>
            View details
          </Button>
          {day !== shownDay && (
            <Button variant="ghost" onClick={() => onShowDay(day)}>
              Show on schedule
            </Button>
          )}
        </div>
      </>
    )
  }

  return (
    <Panel
      title="Your next booking"
      icon="calendar"
      tone="secondary"
      aside={
        // The padding gives the link a 40px tap area without changing its look.
        <Link
          to="/bookings"
          className="-my-2.5 inline-flex min-h-10 items-center rounded-md px-1 text-sm font-medium text-accent underline-offset-2 hover:underline"
        >
          My Bookings
        </Link>
      }
    >
      {body}
    </Panel>
  )
}
