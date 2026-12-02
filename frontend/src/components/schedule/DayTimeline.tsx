import { useEffect, useRef, type CSSProperties } from 'react'
import type { Availability, ScheduledBooking } from '../../api/types'
import { initials } from '../../lib/initials'
import { formatTime, formatTimeRange, minutesBetween } from '../../lib/time'
import { Icon } from '../ui/Icon'

// Height of one slot row: 2.5rem (40px) on phones, a comfortable touch target;
// 2rem from 640px up. Set as the CSS variable --row on the grid.
const ROW = 'var(--row)'
const PADDING_REM = 0.75 // space above the first row and below the last

interface DayTimelineProps {
  availability: Availability & { window: NonNullable<Availability['window']> }
  now: number
  onBookSlot: (start: number) => void
  onOpenBooking: (booking: ScheduledBooking) => void
}

/**
 * The day as a vertical timeline, drawn to scale: one row per slot, booked
 * time as filled blocks, free time as rows that can be clicked to book.
 * It renders the API's `window` and `intervals` as they are, so every slot the
 * server offers is here; nothing is hidden or added.
 *
 * A whole day (when no office hours are configured) is 48 rows, so the
 * timeline scrolls inside its own area instead of stretching the page, and it
 * opens where the employee is likely to look: the current time today,
 * otherwise the first booking, otherwise the start of the window.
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

  // Where to open: the row of "now", the first booking, or the top.
  const firstBooked = intervals.find((interval) => interval.status === 'booked')
  const focusRow = showNow ? rowOf(now) : firstBooked ? rowOf(firstBooked.start_at) : 1

  // Scroll once per day shown, not on every refresh, so a background update
  // never moves the timeline under the employee's pointer.
  const scroller = useRef<HTMLDivElement>(null)
  const scrolledFor = useRef<string | null>(null)
  useEffect(() => {
    const element = scroller.current
    if (!element || scrolledFor.current === window.start_at) return
    scrolledFor.current = window.start_at
    // Measure the rendered row height (it depends on the screen width).
    const firstRow = element.querySelector<HTMLElement>('[data-row]')
    const rowPx = firstRow?.getBoundingClientRect().height ?? 0
    // Keep one row of context above the target.
    element.scrollTop = Math.max(0, (focusRow - 2) * rowPx)
  })

  const gridStyle: CSSProperties = {
    gridTemplateColumns: '4rem minmax(0, 1fr)',
    gridTemplateRows: `repeat(${rowCount}, ${ROW})`,
    paddingBlock: `${PADDING_REM}rem`,
  }

  return (
    <div
      ref={scroller}
      // A scrollable area must be reachable by keyboard even when nothing in it is focusable.
      // Its surrounding panel is the "Timeline" section, so this is just the slots.
      // Phones: scrolling passes on to the page at either end, so a swipe inside the
      // timeline never traps the user; from 640px the area keeps its own scroll.
      tabIndex={0}
      role="group"
      aria-label="Time slots"
      // From 1024px it fills its panel, which is sized to the viewport: the timeline is
      // then the one scrolling area, with all 24 hours inside it and no page scroll.
      className="max-h-[min(44rem,62vh)] overflow-y-auto bg-surface sm:max-h-[min(44rem,74vh)] sm:overscroll-contain lg:max-h-none lg:min-h-0 lg:flex-1"
    >
      {/*
        isolate: the z-10/20/30 layers below only order slots, the now-line and bookings
        among themselves. Without its own stacking context the bookings' z-30 would
        compete with the app header (sticky, z-30) and, coming later in the page, paint
        over the fixed bottom navigation on narrower screens and take its taps.
      */}
      <div className="relative isolate grid pr-4 [--row:2.5rem] sm:[--row:2rem]" style={gridStyle}>
        {/* Hour labels and grid lines */}
        {rows.map((at, index) => {
          const onTheHour = formatTime(at).endsWith(':00')
          // An hour label within 15 minutes of now would sit under the time tag.
          const nearNow = showNow && Math.abs(at - now) < 15 * 60_000
          return (
            <div key={at} className="contents" aria-hidden="true">
              <div
                className="-translate-y-2 pr-3 text-right text-xs font-medium text-ink-secondary"
                style={{ gridRow: index + 1, gridColumn: 1 }}
              >
                {onTheHour && !nearNow ? formatTime(at) : ''}
              </div>
              <div
                data-row
                className={`border-t ${onTheHour ? 'border-line' : 'border-dashed border-line/70'}`}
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
                // Your bookings: solid accent. Others': a grey block with the booker's initials.
                className={`z-30 mx-0.5 my-px flex min-w-0 items-center gap-3 overflow-hidden rounded-lg px-3 text-left text-sm ${
                  booking.is_mine
                    ? 'bg-accent text-on-accent hover:bg-accent-strong'
                    : 'border-l-4 border-booked-edge bg-booked text-ink hover:bg-line'
                }`}
              >
                <span className={`flex min-w-0 flex-1 ${compact ? 'items-center gap-2' : 'flex-col'}`}>
                  <span className="truncate font-semibold">{booking.title}</span>
                  {/* Light text on the accent fill (4.8:1); secondary on grey (muted is too faint there). */}
                  <span
                    className={`truncate text-xs ${booking.is_mine ? 'text-accent-soft' : 'text-ink-secondary'}`}
                  >
                    <span className="sr-only">Booked, </span>
                    {formatTimeRange(booking.start_at, booking.end_at)} · {booking.booked_by}
                    {booking.is_mine && ' (you)'}
                  </span>
                </span>
                {!compact && (
                  <span
                    aria-hidden="true"
                    className={`hidden size-7 shrink-0 items-center justify-center rounded-full text-[0.6875rem] font-semibold sm:inline-flex ${
                      booking.is_mine ? 'bg-on-accent text-accent' : 'bg-surface text-ink-secondary ring-1 ring-line-strong'
                    }`}
                  >
                    {initials(booking.booked_by)}
                  </span>
                )}
              </button>
            )
          }

          // Free time: one row per slot. Past slots cannot be booked.
          const first = rowOf(interval.start_at)
          const last = rowOf(interval.end_at)
          return Array.from({ length: Math.max(0, last - first) }, (_, offset) => {
            const start = windowStart + (first - 1 + offset) * slotMs
            const style = { gridRow: first + offset, gridColumn: 2 }
            if (start < now) {
              return <div key={start} style={style} className="z-10 mx-0.5 my-px rounded-md bg-canvas" />
            }
            // Always visibly a button (a plus and its time), so it works without
            // hover on touch screens; outlined only on hover and focus, to keep the day calm.
            return (
              <button
                key={start}
                type="button"
                onClick={() => onBookSlot(start)}
                aria-label={`Book from ${formatTime(start)}`}
                style={style}
                className="z-10 mx-0.5 my-px flex items-center gap-1.5 rounded-lg px-3 text-left text-xs font-medium text-accent hover:bg-accent-soft hover:text-accent-strong hover:ring-1 hover:ring-accent/40 focus-visible:bg-accent-soft"
              >
                <Icon name="plus" size={12} />
                {formatTime(start)}
              </button>
            )
          })
        })}

        {showNow && (
          <div
            aria-hidden="true"
            // Above available and past slots, but beneath booking blocks (z-30), so it
            // can never look like a strikethrough on a booking that is in progress.
            // The time tag in the hour column always marks the current time.
            className="pointer-events-none absolute right-[1.125rem] left-[4.125rem] z-20 border-t-2 border-accent"
            style={{
              top: `calc(${PADDING_REM}rem + (100% - ${2 * PADDING_REM}rem) * ${nowOffset / 100})`,
            }}
          >
            {/* The current time, in the hour column on the line (the hour label it would cover is hidden). */}
            <span className="absolute -top-[0.6875rem] -left-[3.625rem] rounded-full bg-accent px-1.5 py-0.5 text-[0.6875rem] leading-none font-semibold text-on-accent">
              {formatTime(now)}
            </span>
          </div>
        )}
      </div>
    </div>
  )
}
