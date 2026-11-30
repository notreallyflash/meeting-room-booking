import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { useAvailability } from '../api/availability'
import { errorMessage } from '../api/client'
import type { Availability } from '../api/types'
import { BookingDetailsDialog } from '../components/bookings/BookingDetailsDialog'
import { NewBookingDialog } from '../components/bookings/NewBookingDialog'
import { fromSchedule, type BookingSummary } from '../components/bookings/summary'
import { DateNav } from '../components/schedule/DateNav'
import { DayTimeline } from '../components/schedule/DayTimeline'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { bookableRanges, type Range } from '../lib/schedule'
import { formatDay, formatTimeRange, isValidDay, today } from '../lib/time'
import { useNow } from '../lib/useNow'

type Open = { kind: 'new'; start?: number } | { kind: 'details'; booking: BookingSummary } | null

function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted" aria-label="Legend">
      <li className="flex items-center gap-1.5">
        <span className="size-3 rounded-sm border border-line bg-surface" aria-hidden="true" />
        Available
      </li>
      <li className="flex items-center gap-1.5">
        <span className="size-3 rounded-sm border-l-[3px] border-booked-edge bg-booked" aria-hidden="true" />
        Booked
      </li>
      <li className="flex items-center gap-1.5">
        <span className="size-3 rounded-sm border-l-[3px] border-accent bg-booked" aria-hidden="true" />
        Your booking
      </li>
    </ul>
  )
}

/** The answer to "when is the room free?" in one line, before any scrolling. */
function FreeTimes({ ranges, onPick }: { ranges: Range[]; onPick: (start: number) => void }) {
  if (ranges.length === 0) {
    return (
      <p className="flex items-center gap-2 text-sm">
        <span className="size-2 rounded-full bg-booked-edge" aria-hidden="true" />
        No time left to book on this day.
      </p>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <p className="flex items-center gap-2 text-sm font-medium text-available">
        <span className="size-2 rounded-full bg-available" aria-hidden="true" />
        Available
      </p>
      <ul className="flex flex-wrap gap-1.5" aria-label="Available times">
        {ranges.map((range) => (
          <li key={range.start}>
            <button
              type="button"
              onClick={() => onPick(range.start)}
              className="rounded-full border border-line bg-surface px-2.5 py-1 text-sm tabular-nums hover:border-accent hover:bg-accent-soft"
            >
              {formatTimeRange(range.start, range.end)}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Confirmed bookings that sit outside the bookable window, e.g. made before office hours were set. */
function OutsideWindow({
  availability,
  onOpen,
}: {
  availability: Availability
  onOpen: (booking: BookingSummary) => void
}) {
  const shown = new Set(availability.intervals.map((interval) => interval.booking_id))
  const outside = availability.bookings.filter((booking) => !shown.has(booking.id))
  if (outside.length === 0) return null
  return (
    <section className="mt-6">
      <h2 className="text-sm font-medium">
        {availability.window ? 'Bookings outside the regular hours' : 'Bookings on this day'}
      </h2>
      <ul className="mt-2 divide-y divide-line rounded-lg border border-line bg-surface">
        {outside.map((booking) => (
          <li key={booking.id}>
            <button
              type="button"
              onClick={() => onOpen(fromSchedule(booking))}
              className="flex w-full flex-wrap gap-x-3 px-3 py-2 text-left text-sm hover:bg-canvas"
            >
              <span className="tabular-nums">{formatTimeRange(booking.start_at, booking.end_at)}</span>
              <span className="font-medium">{booking.title}</span>
              <span className="text-muted">{booking.booked_by}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function SchedulePage() {
  const [params, setParams] = useSearchParams()
  const requested = params.get('date')
  const day = isValidDay(requested) ? requested : today()
  const now = useNow()
  const availability = useAvailability(day)
  const [open, setOpen] = useState<Open>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const data = availability.data
  const isPast = day < today()
  const ranges = data ? bookableRanges(data, now) : []

  function goTo(next: string) {
    setNotice(null)
    setParams(next === today() ? {} : { date: next })
  }

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <p className="text-sm text-muted">{data?.room_name ?? 'Meeting room'}</p>
          <h1 className="text-2xl font-semibold tracking-tight">
            {formatDay(day)}
            {day === today() && <span className="ml-2 text-base font-normal text-muted">Today</span>}
          </h1>
        </div>
        <Button variant="primary" disabled={isPast} onClick={() => setOpen({ kind: 'new' })}>
          <span aria-hidden="true">+</span> Book
        </Button>
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <DateNav day={day} onChange={goTo} />
        <Legend />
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

        {availability.isPending && (
          <p role="status" className="rounded-lg border border-line bg-surface p-8 text-center text-sm text-muted">
            Loading the schedule…
          </p>
        )}

        {availability.isError && (
          <Alert
            tone="error"
            action={
              <Button size="sm" onClick={() => availability.refetch()} disabled={availability.isFetching}>
                Try again
              </Button>
            }
          >
            {errorMessage(availability.error)}
          </Alert>
        )}

        {data && (
          <>
            {isPast ? (
              <Alert>This date is in the past. You can view it, but it can no longer be booked.</Alert>
            ) : !data.is_working_day ? (
              <Alert>The room cannot be booked on this day.</Alert>
            ) : (
              <FreeTimes ranges={ranges} onPick={(start) => setOpen({ kind: 'new', start })} />
            )}

            {data.window && data.bookings.length === 0 && !isPast && (
              <p className="text-sm text-muted">Nothing is booked yet. Select any time below to book it.</p>
            )}

            {data.window && (
              <DayTimeline
                availability={{ ...data, window: data.window }}
                now={now}
                onBookSlot={(start) => setOpen({ kind: 'new', start })}
                onOpenBooking={(booking) => setOpen({ kind: 'details', booking: fromSchedule(booking) })}
              />
            )}

            <OutsideWindow
              availability={data}
              onOpen={(booking) => setOpen({ kind: 'details', booking })}
            />
          </>
        )}
      </div>

      {open?.kind === 'new' && (
        <NewBookingDialog
          initialDay={day}
          initialStart={open.start}
          onClose={() => setOpen(null)}
          onBooked={(booking) => {
            setOpen(null)
            setNotice(
              `Booked: ${booking.title}, ${formatTimeRange(booking.start_at, booking.end_at)}.`,
            )
          }}
        />
      )}
      {open?.kind === 'details' && (
        <BookingDetailsDialog
          booking={open.booking}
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
