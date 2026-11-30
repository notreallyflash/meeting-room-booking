import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useSession } from '../api/auth'
import { useMyBookings } from '../api/bookings'
import { errorMessage } from '../api/client'
import type { Booking, BookingScope } from '../api/types'
import { BookingDetailsDialog } from '../components/bookings/BookingDetailsDialog'
import { StatusBadge } from '../components/bookings/StatusBadge'
import { fromOwnBooking, type BookingSummary } from '../components/bookings/summary'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { formatDayShort, formatTimeRange, officeDay } from '../lib/time'
import { useNow } from '../lib/useNow'

const SCOPES: { scope: BookingScope; label: string }[] = [
  { scope: 'upcoming', label: 'Upcoming' },
  { scope: 'past', label: 'Past' },
]

function BookingRow({
  booking,
  now,
  onOpen,
}: {
  booking: Booking
  now: number
  onOpen: () => void
}) {
  const ended = Date.parse(booking.end_at) <= now
  const day = officeDay(booking.start_at)
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 px-4 py-3 text-left hover:bg-canvas sm:grid-cols-[9rem_7.5rem_minmax(0,1fr)_auto]"
      >
        <span className="text-sm text-muted sm:text-ink">{formatDayShort(day)}</span>
        <span className="col-start-1 text-sm text-muted tabular-nums sm:col-start-auto">
          {formatTimeRange(booking.start_at, booking.end_at)}
        </span>
        <span
          className={`col-start-1 row-start-1 truncate text-sm font-medium sm:col-start-auto sm:row-start-auto ${
            booking.status === 'cancelled' ? 'text-muted line-through' : ''
          }`}
        >
          {booking.title}
        </span>
        <span className="col-start-2 row-span-3 row-start-1 sm:col-start-auto sm:row-span-1 sm:row-start-auto">
          <StatusBadge status={booking.status} ended={ended} />
        </span>
      </button>
    </li>
  )
}

export function MyBookingsPage() {
  const [params, setParams] = useSearchParams()
  const scope: BookingScope = params.get('scope') === 'past' ? 'past' : 'upcoming'
  const now = useNow()
  const session = useSession()
  const bookings = useMyBookings(scope)
  const [open, setOpen] = useState<BookingSummary | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">My Bookings</h1>
        <Link
          to="/"
          className="inline-flex h-10 items-center rounded-md bg-accent px-4 text-sm font-medium text-on-accent hover:bg-accent-strong"
        >
          <span aria-hidden="true" className="mr-1.5">
            +
          </span>
          Book
        </Link>
      </div>

      <div className="mt-4 flex gap-1 border-b border-line" role="group" aria-label="Which bookings to show">
        {SCOPES.map((item) => (
          <button
            key={item.scope}
            type="button"
            aria-pressed={scope === item.scope}
            onClick={() => {
              setNotice(null)
              setParams(item.scope === 'upcoming' ? {} : { scope: item.scope })
            }}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              scope === item.scope
                ? 'border-accent font-medium text-ink'
                : 'border-transparent text-muted hover:text-ink'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="mt-5 space-y-4">
        {notice && (
          <Alert
            tone="success"
            action={
              <Button variant="ghost" size="sm" onClick={() => setNotice(null)}>
                Dismiss
              </Button>
            }
          >
            {notice}
          </Alert>
        )}

        {bookings.isPending && (
          <p role="status" className="rounded-lg border border-line bg-surface p-8 text-center text-sm text-muted">
            Loading your bookings…
          </p>
        )}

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

        {bookings.data?.length === 0 && (
          <div className="rounded-lg border border-dashed border-line p-8 text-center">
            <p className="text-sm font-medium">
              {scope === 'upcoming' ? 'You have no upcoming bookings.' : 'You have no past bookings.'}
            </p>
            {scope === 'upcoming' && (
              <p className="mt-1 text-sm text-muted">
                Open the{' '}
                <Link to="/" className="text-accent underline underline-offset-2">
                  room schedule
                </Link>{' '}
                to book a time.
              </p>
            )}
          </div>
        )}

        {bookings.data && bookings.data.length > 0 && session.data && (
          <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
            {bookings.data.map((booking) => (
              <BookingRow
                key={booking.id}
                booking={booking}
                now={now}
                onOpen={() => setOpen(fromOwnBooking(booking, session.data!))}
              />
            ))}
          </ul>
        )}
      </div>

      {open && (
        <BookingDetailsDialog
          booking={open}
          onClose={() => setOpen(null)}
          onCancelled={(booking) => {
            setOpen(null)
            setNotice(`Cancelled: ${booking.title}.`)
          }}
        />
      )}
    </>
  )
}
