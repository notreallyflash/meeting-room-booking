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
import { NextBookingPanel } from '../components/schedule/NextBookingPanel'
import { RoomHeader } from '../components/schedule/RoomHeader'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Icon } from '../components/ui/Icon'
import { Panel } from '../components/ui/Panel'
import { Toast } from '../components/ui/Toast'
import { bookableRanges, type Range } from '../lib/schedule'
import { describeBooking, formatDay, formatTimeRange, isValidDay, today } from '../lib/time'
import { useNow } from '../lib/useNow'
import { SLOW_NOTICE, useSlowNotice } from '../lib/useSlowNotice'

type Open = { kind: 'new'; start?: number } | { kind: 'details'; booking: BookingSummary } | null

function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted" aria-label="Legend">
      <li className="flex items-center gap-1.5">
        <span className="inline-flex size-3.5 items-center justify-center rounded-sm text-accent ring-1 ring-line-strong" aria-hidden="true">
          <Icon name="plus" size={10} />
        </span>
        Available
      </li>
      <li className="flex items-center gap-1.5">
        <span className="size-3.5 rounded-sm border-l-[3px] border-booked-edge bg-booked" aria-hidden="true" />
        Booked
      </li>
      <li className="flex items-center gap-1.5">
        <span className="size-3.5 rounded-sm bg-accent" aria-hidden="true" />
        Your booking
      </li>
    </ul>
  )
}

/** The answer to "when is the room available?": each available stretch, one click to book it. */
function AvailableTimes({ ranges, onPick }: { ranges: Range[]; onPick: (start: number) => void }) {
  if (ranges.length === 0) {
    return (
      <p className="flex items-center gap-2 text-ink-secondary">
        <span className="size-2 rounded-full bg-booked-edge" aria-hidden="true" />
        No time left to book on this day.
      </p>
    )
  }
  return (
    <>
      <ul className="space-y-2" aria-label="Available times">
        {ranges.map((range) => (
          <li key={range.start}>
            <button
              type="button"
              onClick={() => onPick(range.start)}
              className="group flex w-full items-center gap-3 rounded-lg border border-success/25 bg-success-soft px-3 py-2.5 text-left font-medium text-success hover:border-success hover:bg-surface"
            >
              <Icon name="clock" />
              <span className="flex-1">{formatTimeRange(range.start, range.end)}</span>
              <Icon name="chevron-right" className="opacity-60 group-hover:opacity-100" />
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">Choose a time to start a booking.</p>
    </>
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
    <section>
      <h2 className="text-sm font-semibold">
        {availability.window ? 'Bookings outside the regular hours' : 'Bookings on this day'}
      </h2>
      <ul className="mt-2 divide-y divide-line rounded-lg border border-line bg-surface">
        {outside.map((booking) => (
          <li key={booking.id}>
            <button
              type="button"
              onClick={() => onOpen(fromSchedule(booking))}
              className="flex w-full flex-wrap gap-x-3 px-4 py-2.5 text-left hover:bg-canvas"
            >
              <span>{formatTimeRange(booking.start_at, booking.end_at)}</span>
              <span className="min-w-0 font-medium break-words">{booking.title}</span>
              <span className="text-muted">
                {booking.booked_by}
                {booking.is_mine && ' (you)'}
              </span>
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
  const slowLoad = useSlowNotice(availability.isPending)

  const data = availability.data
  const isToday = day === today()
  const isPast = day < today()
  const ranges = data ? bookableRanges(data, now) : []
  // One explanation for a day that cannot be booked, shown once (main column).
  const unbookable = !data
    ? null
    : isPast
      ? 'This date has passed. You can view it but not book it.'
      : !data.is_working_day || !data.window
        ? "The room can't be booked on this day."
        : null

  function goTo(next: string) {
    setNotice(null)
    setParams(next === today() ? {} : { date: next })
  }

  return (
    <>
      <RoomHeader
        roomName={data?.room_name}
        data={data}
        ranges={ranges}
        now={now}
        isToday={isToday}
        bookable={!!data && !unbookable}
        title={
          // Today is shown by the (disabled) Today button beside it, not a second label.
          <h1 className="text-2xl font-semibold tracking-tight sm:text-[1.75rem] sm:leading-9">
            {formatDay(day)}
          </h1>
        }
        actions={
          <>
            <DateNav day={day} onChange={goTo} />
            <Button
              variant="primary"
              disabled={isPast}
              onClick={() => setOpen({ kind: 'new' })}
              className="w-full sm:w-auto"
            >
              <Icon name="plus" />
              Book
            </Button>
          </>
        }
      />

      <Toast message={notice} onDismiss={() => setNotice(null)} />

      <div className="mt-6 space-y-6">
        {/*
          Desktop: the timeline (main) beside a narrower side column. Narrower: one
          column, side column first. It also comes first in the page order, so
          keyboard and screen-reader users reach the available-time shortcuts before
          the per-slot buttons. "Your next booking" does not depend on the day's
          schedule and loads alongside it.
        */}
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_19rem] lg:items-start">
          <div className="space-y-6 lg:sticky lg:top-6 lg:col-start-2 lg:row-start-1">
            {data && !unbookable && (
              <Panel title="Available times" icon="clock" tone="secondary">
                <AvailableTimes ranges={ranges} onPick={(start) => setOpen({ kind: 'new', start })} />
              </Panel>
            )}
            <NextBookingPanel
              now={now}
              shownDay={day}
              onShowDay={goTo}
              onOpen={(booking) => setOpen({ kind: 'details', booking })}
            />
          </div>

          <div className="min-w-0 space-y-6 lg:col-start-1 lg:row-start-1">
            {/* Loading, error and the day itself are mutually exclusive: one message at a time. */}
            {availability.isPending && (
              <div role="status" className="rounded-xl border border-line bg-surface p-8 text-center text-muted">
                <p>Loading the schedule…</p>
                {slowLoad && <p className="mt-2 text-sm">{SLOW_NOTICE}</p>}
              </div>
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
                {unbookable && <Alert tone="warning">{unbookable}</Alert>}

                {data.window && (
                  // From 1024px the panel takes the rest of the viewport (page padding, the
                  // room header and the gap above it come to about 17.75rem), so the timeline
                  // is the only thing that scrolls and the page itself does not.
                  <Panel
                    title="Timeline"
                    icon="timeline"
                    aside={<Legend />}
                    flush
                    fill
                    className="lg:h-[calc(100dvh-17.75rem)] lg:min-h-[24rem]"
                  >
                    {data.bookings.length === 0 && !isPast && (
                      <p className="border-b border-line bg-accent-soft px-5 py-2.5 text-sm text-ink-secondary">
                        Nothing is booked yet. Choose any available time to book it.
                      </p>
                    )}
                    <DayTimeline
                      availability={{ ...data, window: data.window }}
                      now={now}
                      onBookSlot={(start) => setOpen({ kind: 'new', start })}
                      onOpenBooking={(booking) => setOpen({ kind: 'details', booking: fromSchedule(booking) })}
                    />
                  </Panel>
                )}

                <OutsideWindow
                  availability={data}
                  onOpen={(booking) => setOpen({ kind: 'details', booking })}
                />
              </>
            )}
          </div>
        </div>
      </div>

      {open?.kind === 'new' && (
        <NewBookingDialog
          roomName={data?.room_name}
          initialDay={day}
          initialStart={open.start}
          onClose={() => setOpen(null)}
          onBooked={(booking) => {
            setOpen(null)
            setNotice(describeBooking('Booked', booking))
          }}
        />
      )}
      {open?.kind === 'details' && (
        <BookingDetailsDialog
          booking={open.booking}
          onClose={() => setOpen(null)}
          onCancelled={(booking) => {
            setOpen(null)
            setNotice(describeBooking('Cancelled', booking))
          }}
        />
      )}
    </>
  )
}
