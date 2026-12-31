import { useId, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useSession } from '../api/auth'
import { useMyBookings } from '../api/bookings'
import { errorMessage } from '../api/client'
import { useRooms } from '../api/rooms'
import type { Booking, BookingScope } from '../api/types'
import { BookingDetailsDialog } from '../components/bookings/BookingDetailsDialog'
import { StatusBadge } from '../components/bookings/StatusBadge'
import { fromOwnBooking, type BookingSummary } from '../components/bookings/summary'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Icon } from '../components/ui/Icon'
import { Toast, type ToastTone } from '../components/ui/Toast'
import { calendarSyncTone, withCalendarSyncNote } from '../lib/calendarSync'
import { peopleLabel, roomNameFor } from '../lib/rooms'
import {
  addDays,
  describeBooking,
  formatDay,
  formatDayShort,
  formatDuration,
  formatEndTime,
  formatTime,
  minutesBetween,
  officeDay,
  today,
} from '../lib/time'
import { useNow } from '../lib/useNow'

const SCOPES: { scope: BookingScope; label: string }[] = [
  { scope: 'upcoming', label: 'Upcoming' },
  // Cancelled bookings are listed here even when their date is still ahead.
  { scope: 'past', label: 'Past & cancelled' },
]

/** Consecutive bookings on the same office day, in the order the API sent them. */
function groupByDay(bookings: Booking[]): { day: string; bookings: Booking[] }[] {
  const groups: { day: string; bookings: Booking[] }[] = []
  for (const booking of bookings) {
    const day = officeDay(booking.start_at)
    const last = groups[groups.length - 1]
    if (last?.day === day) last.bookings.push(booking)
    else groups.push({ day, bookings: [booking] })
  }
  return groups
}

function relativeDay(day: string): string | null {
  if (day === today()) return 'Today'
  if (day === addDays(today(), 1)) return 'Tomorrow'
  if (day === addDays(today(), -1)) return 'Yesterday'
  return null
}

const MONTH = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', month: 'short' })

function BookingRow({
  booking,
  roomName,
  now,
  onOpen,
}: {
  booking: Booking
  /** undefined while the room list is loading. */
  roomName: string | undefined
  now: number
  onOpen: () => void
}) {
  const ended = Date.parse(booking.end_at) <= now
  const cancelled = booking.status === 'cancelled'
  const inProgress = !ended && Date.parse(booking.start_at) <= now
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className="group flex w-full items-center gap-4 px-4 py-3.5 text-left hover:bg-canvas focus-visible:bg-canvas sm:px-5"
      >
        {/* The date is in the group heading; it is repeated here for screen readers. */}
        <span className="sr-only">{formatDayShort(officeDay(booking.start_at))}, </span>
        {/* Start time large, end time beneath: the text still reads "13:00 – 14:00". */}
        <span className="w-14 shrink-0 border-r border-line pr-4 leading-tight">
          <span className={`block text-base font-semibold ${cancelled ? 'text-muted' : 'text-ink'}`}>
            {formatTime(booking.start_at)}
          </span>
          <span className="block text-xs whitespace-nowrap text-muted"> – {formatEndTime(booking.end_at)}</span>
        </span>
        <span className="min-w-0 flex-1">
          <span
            className={`block truncate font-semibold ${cancelled ? 'text-muted line-through' : 'text-ink'}`}
          >
            {booking.title}
          </span>
          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <Icon name="clock" size={12} />
              {formatDuration(minutesBetween(booking.start_at, booking.end_at))}
            </span>
            {roomName && (
              <span className="flex min-w-0 items-center gap-1.5">
                <Icon name="door" size={12} />
                {roomName}
              </span>
            )}
            {booking.attendee_count !== null && (
              <span className="flex items-center gap-1.5">
                <Icon name="users" size={12} />
                {peopleLabel(booking.attendee_count)}
              </span>
            )}
            {booking.has_workspace && (
              <span className="flex items-center gap-1.5 font-medium text-ink-secondary" data-has-workspace>
                <Icon name="list" size={12} />
                Meeting notes
              </span>
            )}
            {booking.cancelled_by_office && (
              <span className="flex items-center gap-1.5 font-medium text-ink-secondary" data-cancelled-by-office>
                <Icon name="info" size={12} />
                Cancelled by the office
              </span>
            )}
            {/* Only when Google Calendar has not caught up; nothing while all is well. */}
            {booking.calendar_sync === 'failed' && (
              <span className="flex items-center gap-1.5 font-medium text-danger" data-calendar-sync="failed">
                <Icon name="info" size={12} />
                Google Calendar not updated
              </span>
            )}
            {booking.calendar_sync === 'pending' && (
              <span className="flex items-center gap-1.5" data-calendar-sync="pending">
                <Icon name="clock" size={12} />
                Google Calendar updating
              </span>
            )}
            {/* Phones: the status sits under the title, leaving the title the full width. */}
            <span className="sm:hidden">
              <StatusBadge status={booking.status} ended={ended} inProgress={inProgress} />
            </span>
          </span>
        </span>
        <span className="hidden sm:inline-flex">
          <StatusBadge status={booking.status} ended={ended} inProgress={inProgress} />
        </span>
        <Icon name="chevron-right" className="text-muted group-hover:text-ink" />
      </button>
    </li>
  )
}

function DayGroup({ day, children }: { day: string; children: ReactNode }) {
  const headingId = useId()
  const relative = relativeDay(day)
  const [, , dayOfMonth] = day.split('-')
  return (
    <section aria-labelledby={headingId}>
      <div className="mb-3 flex items-center gap-3">
        {/* A calendar leaf: month over day number. */}
        <span
          aria-hidden="true"
          className="flex w-10 shrink-0 flex-col overflow-hidden rounded-md border border-line bg-surface text-center"
        >
          <span className="bg-accent text-[0.625rem] leading-4 font-semibold tracking-wide text-on-accent uppercase">
            {MONTH.format(new Date(`${day}T00:00:00Z`))}
          </span>
          <span className="text-sm leading-6 font-semibold">{Number(dayOfMonth)}</span>
        </span>
        <h2 id={headingId} className="flex flex-wrap items-center gap-x-2 font-semibold text-ink">
          {formatDay(day)}
          {relative && (
            <span className="rounded-full bg-accent-soft px-2 py-0.5 text-xs font-semibold text-accent">
              {relative}
            </span>
          )}
        </h2>
      </div>
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
        {children}
      </ul>
    </section>
  )
}

function LoadingList() {
  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface">
      <p role="status" className="border-b border-line px-5 py-3 text-muted">
        Loading your bookings…
      </p>
      <div aria-hidden="true" className="divide-y divide-line">
        {[0, 1, 2].map((row) => (
          <div key={row} className="flex items-center gap-4 px-4 py-4">
            <span className="h-3 w-28 rounded bg-booked motion-safe:animate-pulse" />
            <span className="h-3 flex-1 rounded bg-booked motion-safe:animate-pulse" />
            <span className="h-5 w-20 rounded-full bg-booked motion-safe:animate-pulse" />
          </div>
        ))}
      </div>
    </div>
  )
}

function EmptyState({ scope }: { scope: BookingScope }) {
  return (
    // Compact: one row from 640px (icon, then the message), stacked and centred on phones.
    <div className="flex flex-col items-center gap-3 rounded-xl border border-line bg-surface px-5 py-6 text-center sm:flex-row sm:gap-4 sm:text-left">
      <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
        <Icon name="calendar" size={20} />
      </span>
      <div>
        <p className="font-semibold">
          {scope === 'upcoming' ? 'You have no upcoming bookings.' : 'You have no past bookings.'}
        </p>
        {scope === 'upcoming' ? (
          <p className="mt-0.5 text-muted">
            Open the{' '}
            <Link to="/" className="font-medium text-accent underline underline-offset-2">
              room schedule
            </Link>{' '}
            to book a time.
          </p>
        ) : (
          <p className="mt-0.5 text-muted">Bookings appear here once they have ended or been cancelled.</p>
        )}
      </div>
    </div>
  )
}

export function MyBookingsPage() {
  const [params, setParams] = useSearchParams()
  const scope: BookingScope = params.get('scope') === 'past' ? 'past' : 'upcoming'
  const now = useNow()
  const session = useSession()
  const bookings = useMyBookings(scope)
  const rooms = useRooms()
  const [open, setOpen] = useState<BookingSummary | null>(null)
  const [notice, setNotice] = useState<{ message: string; tone: ToastTone } | null>(null)

  return (
    // A single-column list reads best at this width; centred in the main area, so wide
    // screens do not leave all the space on one side.
    <div className="mx-auto max-w-4xl">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-[1.75rem] sm:leading-9">
            My Bookings
          </h1>
          <p className="mt-1 text-muted">Your upcoming and past bookings.</p>
        </div>
        <Link
          to="/"
          className="inline-flex h-11 items-center gap-2 rounded-md border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-canvas sm:h-10"
        >
          <Icon name="timeline" />
          Go to schedule
        </Link>
      </div>

      <div
        className="mt-6 inline-flex rounded-lg border border-line bg-surface p-1"
        role="group"
        aria-label="Which bookings to show"
      >
        {SCOPES.map((item) => (
          <button
            key={item.scope}
            type="button"
            aria-pressed={scope === item.scope}
            onClick={() => {
              setNotice(null)
              setParams(item.scope === 'upcoming' ? {} : { scope: item.scope })
            }}
            className={`flex h-11 items-center rounded-md px-4 text-sm font-medium sm:h-10 ${
              scope === item.scope ? 'bg-ink text-white' : 'text-ink-secondary hover:bg-canvas-deep hover:text-ink'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <Toast message={notice?.message ?? null} tone={notice?.tone} onDismiss={() => setNotice(null)} />

      <div className="mt-6 space-y-8">
        {bookings.isPending && <LoadingList />}

        {bookings.isError && (
          <Alert
            tone="error"
            action={
              <Button size="sm" onClick={() => bookings.refetch()} disabled={bookings.isFetching}>
                Try again
              </Button>
            }
          >
            {errorMessage(bookings.error)}
          </Alert>
        )}

        {bookings.data?.length === 0 && <EmptyState scope={scope} />}

        {bookings.data &&
          bookings.data.length > 0 &&
          session.data &&
          groupByDay(bookings.data).map((group) => (
            <DayGroup key={group.day} day={group.day}>
              {group.bookings.map((booking) => (
                <BookingRow
                  key={booking.id}
                  booking={booking}
                  roomName={roomNameFor(rooms.data, booking.room_id)}
                  now={now}
                  onOpen={() => setOpen(fromOwnBooking(booking, session.data!))}
                />
              ))}
            </DayGroup>
          ))}
      </div>

      {open && (
        <BookingDetailsDialog
          booking={open}
          onClose={() => setOpen(null)}
          onCancelled={(booking, calendarSync) => {
            setOpen(null)
            setNotice({
              message: withCalendarSyncNote(describeBooking('Cancelled', booking), calendarSync, true),
              tone: calendarSyncTone(calendarSync),
            })
          }}
        />
      )}
    </div>
  )
}
