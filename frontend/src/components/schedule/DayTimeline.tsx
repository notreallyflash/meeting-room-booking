import type { CSSProperties } from 'react'
import type { Availability, ScheduledBooking } from '../../api/types'
import { formatTime, formatTimeRange, minutesBetween } from '../../lib/time'

const ROW_REM = 1.75 // height of one slot row

interface DayTimelineProps {
  availability: Availability & { window: NonNullable<Availability['window']> }
  now: number
  onBookSlot: (start: number) => void
  onOpenBooking: (booking: ScheduledBooking) => void
}

/**
 * The day as a vertical timeline, drawn to scale: one row per slot, booked
 * time as filled blocks, free time as rows that can be clicked to book.
 * It renders the API's `window` and `intervals` as they are.
 */
export function DayTimeline({ availability, now, onBookSlot, onOpenBooking }: DayTimelineProps) {
  const { window, intervals, bookings, slot_minutes: slot } = availability
  const windowStart = Date.parse(window.start_at)
  const windowEnd = Date.parse(window.end_at)
  const slotMs = slot * 60_000
  const rowCount = Math.max(1, Math.round((windowEnd - windowStart) / slotMs))
  const rowOf = (instant: string | number) =>
    Math.round(minutesBetween(windowStart, instant) / slot) + 1
  const bookingById = new Map(bookings.map((booking) => [booking.id, booking]))

  const rows = Array.from({ length: rowCount }, (_, index) => windowStart + index * slotMs)
  const showNow = now > windowStart && now < windowEnd
  const nowOffset = ((now - windowStart) / (windowEnd - windowStart)) * 100

  const gridStyle: CSSProperties = {
    gridTemplateColumns: '3.25rem minmax(0, 1fr)',
    gridTemplateRows: `repeat(${rowCount}, ${ROW_REM}rem)`,
  }

  return (
    <div className="relative grid rounded-lg border border-line bg-surface py-3 pr-3" style={gridStyle}>
      {/* Hour labels and grid lines */}
      {rows.map((at, index) => {
        const onTheHour = formatTime(at).endsWith(':00')
        return (
          <div key={at} className="contents" aria-hidden="true">
            <div
              className="-translate-y-2 pr-2 text-right text-xs text-muted tabular-nums"
              style={{ gridRow: index + 1, gridColumn: 1 }}
            >
              {onTheHour ? formatTime(at) : ''}
            </div>
            <div
              className={`border-t ${onTheHour ? 'border-line' : 'border-line/50'}`}
              style={{ gridRow: index + 1, gridColumn: 2 }}
            />
          </div>
        )
      })}

      {intervals.map((interval) => {
        if (interval.status === 'booked') {
          const booking = interval.booking_id ? bookingById.get(interval.booking_id) : undefined
          if (!booking) return null
          const startRow = rowOf(interval.start_at)
          const endRow = Math.max(startRow + 1, rowOf(interval.end_at))
          const compact = endRow - startRow === 1
          return (
            <button
              key={interval.start_at}
              type="button"
              onClick={() => onOpenBooking(booking)}
              style={{ gridRow: `${startRow} / ${endRow}`, gridColumn: 2 }}
              className={`z-10 m-px flex min-w-0 overflow-hidden rounded-md border-l-[3px] bg-booked px-2.5 text-left text-sm hover:brightness-95 ${
                booking.is_mine ? 'border-accent' : 'border-booked-edge'
              } ${compact ? 'items-center gap-2' : 'flex-col justify-center'}`}
            >
              <span className="truncate font-medium">{booking.title}</span>
              <span className="truncate text-xs text-muted">
                <span className="sr-only">Booked, </span>
                {formatTimeRange(booking.start_at, booking.end_at)} · {booking.booked_by}
                {booking.is_mine && ' (you)'}
              </span>
            </button>
          )
        }

        // Free time: one row per slot.
        const first = rowOf(interval.start_at)
        const last = rowOf(interval.end_at)
        return Array.from({ length: Math.max(0, last - first) }, (_, offset) => {
          const start = windowStart + (first - 1 + offset) * slotMs
          const style = { gridRow: first + offset, gridColumn: 2 }
          if (start < now) {
            return <div key={start} style={style} className="z-10 m-px rounded-sm bg-canvas" />
          }
          return (
            <button
              key={start}
              type="button"
              onClick={() => onBookSlot(start)}
              aria-label={`Book from ${formatTime(start)}`}
              style={style}
              className="group z-10 m-px rounded-md px-2.5 text-left text-xs font-medium text-accent hover:bg-accent-soft focus-visible:bg-accent-soft"
            >
              <span className="opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100">
                + Book {formatTime(start)}
              </span>
            </button>
          )
        })
      })}

      {showNow && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute right-3 left-[3.25rem] z-20 border-t-2 border-accent"
          style={{ top: `calc(0.75rem + (100% - 1.5rem) * ${nowOffset / 100})` }}
        >
          <span className="absolute -top-[5px] -left-1 size-2 rounded-full bg-accent" />
        </div>
      )}
    </div>
  )
}
