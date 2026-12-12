import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type Ref, type RefObject } from 'react'
import type { Availability, Room, ScheduledBooking } from '../../api/types'
import { minutesFromTop, ROW_PX, spokenBookingTimes, type GridSpan } from '../../lib/calendar'
import { bookableRanges, startOptions } from '../../lib/schedule'
import { formatDay, formatTime, formatTimeRange, officeDay, OFFICE_UTC_OFFSET_MS } from '../../lib/time'
import { Icon } from '../ui/Icon'

const MINUTE = 60_000
const AXIS = '56px'

export interface CalendarColumn {
  key: string
  room: Room
  day: string
  data: Availability
  /** The column's accessible name: the room (Day view) or the room and day (Week view). */
  label: string
  header: ReactNode
}

interface CalendarGridProps {
  label: string
  columns: CalendarColumn[]
  span: GridSpan & { offsets: Map<string, number> }
  now: number
  /** Narrow columns (the Week view, and every view below 1100px): short times in 30-minute blocks. */
  narrow: boolean
  headRef?: Ref<HTMLDivElement>
  bodyRef?: Ref<HTMLDivElement>
  onBook: (room: Room, day: string, start: number) => void
  onOpen: (booking: ScheduledBooking, room: Room) => void
}

/**
 * The room calendar: a time axis and one column per room (Day view) or per day
 * (Week view), drawn from the server's windows and intervals as they are.
 *
 * - Booked time: other employees' bookings in a neutral fill with a dark edge; yours
 *   in soft clay with a terracotta edge and "Yours"; ended bookings flat with an
 *   outline and "Ended". Ownership is the server's `is_mine`, never a name.
 * - Free time that can still be booked: one button per slot, quiet until hover or
 *   focus. One Tab stop for all of them; the arrow keys move between slots and rooms.
 * - The current time: a terracotta line across today's columns, its time in the axis.
 *
 * The page scrolls, not the calendar: its header row stays pinned below the toolbar,
 * and a booking partly scrolled away keeps its title in view.
 */
export function CalendarGrid({ label, columns, span, now, narrow, headRef, bodyRef, onBook, onOpen }: CalendarGridProps) {
  const slotMs = span.slotMinutes * MINUTE
  const rows = Math.max(1, Math.round((span.end - span.start) / slotMs))
  const y = (minutes: number) => (minutes / span.slotMinutes) * ROW_PX
  const template = `${AXIS} repeat(${columns.length}, minmax(0, 1fr))`
  const todayDay = officeDay(now)

  // Every bookable slot, per column: the same times the booking form offers.
  const slotsByColumn = columns.map((column, index) =>
    column.day < todayDay
      ? []
      : startOptions(bookableRanges(column.data, now), column.data.slot_minutes).map((start) => ({
          key: `${index}:${start}`,
          start,
          minutes: minutesFromTop(start, span.offsets.get(column.day)!),
        })),
  )
  const allSlots = slotsByColumn.flat()
  const [active, setActive] = useState<string | null>(null)
  // Where the tab stop was, so when its slot goes (booked, or its time has passed) the stop
  // moves to the next slot of the same column rather than back to the first room.
  const activePlace = useRef<{ column: number; minutes: number } | null>(null)
  const place = activePlace.current
  const sameColumn = place ? slotsByColumn[place.column] ?? [] : []
  const activeKey = allSlots.some((slot) => slot.key === active)
    ? active
    : (sameColumn.find((slot) => slot.minutes >= place!.minutes) ?? sameColumn[sameColumn.length - 1] ?? allSlots[0])?.key

  const body = useRef<HTMLDivElement>(null)
  // What the blocks show: fitting runs again only when this changes (or the size, or the fonts).
  const content = `${narrow}|${columns.map((column) => `${column.key}:${column.data.bookings.map((booking) => `${booking.id}/${booking.title}/${booking.start_at}/${Date.parse(booking.end_at) <= now ? 'ended' : ''}`).join(',')}`).join(';')}|${todayDay}`
  useFitContent(body, content)

  // A slot that had keyboard focus and has just disappeared (the clock moved past it, or a
  // refresh booked it) hands focus to the slot that replaces it, instead of dropping it on the page.
  const focusedSlot = useRef<string | null>(null)
  useLayoutEffect(() => {
    const key = focusedSlot.current
    if (!key || allSlots.some((slot) => slot.key === key)) return
    focusedSlot.current = null
    const current = document.activeElement
    if (current && current !== document.body && current.isConnected) return
    body.current?.querySelector<HTMLElement>(`[data-slot="${activeKey}"]`)?.focus()
  })
  function remember(target: HTMLElement) {
    const key = target.dataset.slot
    if (!key) return
    focusedSlot.current = key
    activePlace.current = { column: Number(target.dataset.column), minutes: Number(target.dataset.minutes) }
    if (key !== active) setActive(key)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const target = (event.target as HTMLElement).closest<HTMLElement>('[data-slot]')
    if (!target) return
    const column = Number(target.dataset.column)
    const list = slotsByColumn[column]
    const index = list.findIndex((slot) => slot.key === target.dataset.slot)
    let next: (typeof list)[number] | undefined
    if (event.key === 'ArrowDown') next = list[index + 1]
    if (event.key === 'ArrowUp') next = list[index - 1]
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      const step = event.key === 'ArrowRight' ? 1 : -1
      const minutes = list[index].minutes
      for (let other = column + step; other >= 0 && other < slotsByColumn.length && !next; other += step) {
        const candidates = slotsByColumn[other]
        next = candidates.find((slot) => slot.minutes >= minutes) ?? candidates[candidates.length - 1]
      }
    }
    if (!next) return
    event.preventDefault()
    body.current?.querySelector<HTMLElement>(`[data-slot="${next.key}"]`)?.focus()
  }

  // The current time, where it falls inside the columns shown.
  const nowColumns = columns
    .map((column, index) => ({ column, index }))
    .filter(({ column }) => column.day === todayDay)
  const nowMinutes = nowColumns.length ? minutesFromTop(now, span.offsets.get(todayDay)!) : -1
  const showNow = nowMinutes > 0 && nowMinutes < rows * span.slotMinutes

  // Hour labels on the axis, at each whole hour inside the span (Kuwait time).
  const hours: { minutes: number; label: string }[] = []
  const firstHour = Math.ceil((span.start + OFFICE_UTC_OFFSET_MS) / (60 * MINUTE)) * 60 * MINUTE - OFFICE_UTC_OFFSET_MS
  for (let at = firstHour; at < span.end; at += 60 * MINUTE) {
    const minutes = (at - span.start) / MINUTE
    if (showNow && Math.abs(minutes - nowMinutes) < 15) continue // the now tag sits there
    hours.push({ minutes, label: formatTime(at) })
  }

  return (
    <section aria-label={label} className="rounded-[10px] border border-line bg-surface">
      <div
        ref={headRef}
        className="sticky top-[var(--head-top,112px)] z-20 grid rounded-t-[10px] border-b border-line bg-surface shadow-[0_-6px_0_var(--color-canvas)]"
        style={{ gridTemplateColumns: template }}
      >
        <div className="flex items-end justify-end pr-2.5 pb-2.5 text-xs font-semibold tracking-[0.02em] text-ink-secondary">
          Time
        </div>
        {columns.map((column) => (
          <div key={column.key} className="min-w-0 border-l border-line">
            {column.header}
          </div>
        ))}
      </div>

      <div
        ref={(element) => {
          body.current = element
          if (typeof bodyRef === 'function') bodyRef(element)
          else if (bodyRef) bodyRef.current = element
        }}
        onKeyDown={onKeyDown}
        onFocus={(event) => remember(event.target)}
        onBlur={(event) => {
          // Focus moving elsewhere on purpose (a dialog, the toolbar) is not a slot disappearing.
          if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget as Node)) focusedSlot.current = null
        }}
        className="relative grid"
        style={{ gridTemplateColumns: template, height: rows * ROW_PX }}
      >
        <div aria-hidden="true" className="relative">
          {hours.map((hour) => (
            <span
              key={hour.minutes}
              className={`absolute right-2.5 w-11 text-right text-xs font-medium text-ink-secondary ${
                hour.minutes === 0 ? '' : '-translate-y-1/2'
              }`}
              style={{ top: hour.minutes === 0 ? 4 : y(hour.minutes) }}
            >
              {hour.label}
            </span>
          ))}
        </div>

        {/* Hour lines and half-hour rules, behind every column. */}
        <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0" style={{ left: AXIS }}>
          {Array.from({ length: rows }, (_, index) => {
            const at = span.start + index * slotMs
            const onTheHour = formatTime(at).endsWith(':00')
            return (
              <div
                key={index}
                className={`absolute inset-x-0 border-t ${onTheHour ? 'border-line' : 'border-rule'}`}
                style={{ top: index * ROW_PX }}
              />
            )
          })}
        </div>

        {columns.map((column, columnIndex) => {
          const columnStart = span.offsets.get(column.day)!
          const pastTo =
            column.day < todayDay
              ? rows * ROW_PX
              : column.day === todayDay
                ? Math.min(rows * ROW_PX, Math.max(0, y(minutesFromTop(now, columnStart))))
                : 0
          const bookings = new Map(column.data.bookings.map((booking) => [booking.id, booking]))
          const dayName = formatDay(column.day)
          return (
            <div key={column.key} role="group" aria-label={column.label} className="relative min-w-0 border-l border-line">
              {pastTo > 0 && (
                <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 bg-past opacity-85" style={{ height: pastTo }} />
              )}

              {slotsByColumn[columnIndex].map((slot) => (
                <button
                  key={slot.key}
                  type="button"
                  data-slot={slot.key}
                  data-column={columnIndex}
                  data-minutes={slot.minutes}
                  data-room={column.room.id}
                  data-day={column.day}
                  data-start={slot.start}
                  tabIndex={slot.key === activeKey ? 0 : -1}
                  onClick={() => onBook(column.room, column.day, slot.start)}
                  aria-label={`Book ${column.room.name} from ${formatTime(slot.start)}, ${dayName}`}
                  className="absolute inset-x-[3px] z-[2] mt-px flex h-[30px] items-center gap-1.5 rounded-[5px] px-2.5 text-left text-[0.8125rem] font-semibold text-transparent hover:bg-accent-soft hover:text-accent-strong hover:shadow-[inset_0_0_0_1px_var(--color-clay-line)] focus-visible:bg-accent-soft focus-visible:text-accent-strong focus-visible:outline-offset-[-2px] active:bg-clay"
                  style={{ top: y(slot.minutes) }}
                >
                  <Icon name="plus" size={14} />
                  {formatTime(slot.start)}
                </button>
              ))}

              {column.data.intervals.map((interval) => {
                if (interval.status !== 'booked' || !interval.booking_id) return null
                const booking = bookings.get(interval.booking_id)
                if (!booking) return null
                const top = y(minutesFromTop(interval.start_at, columnStart))
                const height = y(minutesFromTop(interval.end_at, columnStart)) - top - 2
                return (
                  <BookingBlock
                    key={booking.id}
                    booking={booking}
                    day={column.day}
                    top={top + 1}
                    height={height}
                    ended={Date.parse(booking.end_at) <= now}
                    narrow={narrow}
                    onOpen={() => onOpen(booking, column.room)}
                  />
                )
              })}
            </div>
          )
        })}

        {showNow && (
          <>
            {nowColumns.map(({ index }) => (
              <div
                key={index}
                aria-hidden="true"
                className="pointer-events-none absolute z-[1] h-0 border-t-2 border-accent"
                style={
                  columns.length === nowColumns.length
                    ? { top: y(nowMinutes), left: AXIS, right: 0 }
                    : {
                        top: y(nowMinutes),
                        left: `calc(${AXIS} + (100% - ${AXIS}) / ${columns.length} * ${index})`,
                        width: `calc((100% - ${AXIS}) / ${columns.length})`,
                      }
                }
              />
            ))}
            <span
              aria-hidden="true"
              className="pointer-events-none absolute left-1 z-[4] -translate-y-1/2 rounded bg-accent px-1.5 py-0.5 text-xs font-bold text-on-accent"
              style={{ top: y(nowMinutes) }}
            >
              {formatTime(now)}
            </span>
          </>
        )}
      </div>

      <ul
        aria-label="Legend"
        className="flex flex-wrap gap-x-5 gap-y-2 border-t border-line px-4 py-2.5 text-[0.8125rem] text-ink-secondary"
      >
        <LegendItem swatch="bg-surface shadow-[inset_0_0_0_1px_var(--color-line-strong)]">Available: select a half hour</LegendItem>
        <LegendItem swatch="bg-booked shadow-[inset_4px_0_0_var(--color-booked-edge)]">Booked</LegendItem>
        <LegendItem swatch="bg-own shadow-[inset_4px_0_0_var(--color-own-edge)]">Your booking</LegendItem>
        <LegendItem swatch="bg-past shadow-[inset_0_0_0_1px_var(--color-past-line)]">Ended</LegendItem>
      </ul>
    </section>
  )
}

function LegendItem({ swatch, children }: { swatch: string; children: ReactNode }) {
  return (
    <li className="inline-flex items-center gap-[7px]">
      <span aria-hidden="true" className={`inline-block h-3.5 w-4 rounded-[3px] ${swatch}`} />
      {children}
    </li>
  )
}

interface BookingBlockProps {
  booking: ScheduledBooking
  /** The column's day: an overnight booking's accessible name names the other day. */
  day: string
  top: number
  height: number
  ended: boolean
  narrow: boolean
  onOpen: () => void
}

/**
 * One booking. Content priority: title, then time, then state ("Yours", "Ended"),
 * then who booked it. The booker is shown only where it fits whole (useFitContent);
 * it is always in the accessible name and in the details. Times are never cut.
 */
function BookingBlock({ booking, day, top, height, ended, narrow, onOpen }: BookingBlockProps) {
  const own = booking.is_mine
  const compact = height < 40
  const tall = height >= 76
  const range = formatTimeRange(booking.start_at, booking.end_at)
  const tags = (
    <>
      {ended && (
        <span
          data-tag="ended"
          className="inline-flex h-4 shrink-0 items-center rounded-[3px] px-[5px] text-[11px] font-bold tracking-[0.02em] text-ink-secondary shadow-[inset_0_0_0_1px_var(--color-past-line)]"
        >
          Ended
        </span>
      )}
      {own && (
        <span
          data-tag="yours"
          className={`inline-flex h-4 shrink-0 items-center rounded-[3px] px-[5px] text-[11px] font-bold tracking-[0.02em] ${
            ended ? 'text-ink-secondary shadow-[inset_0_0_0_1px_var(--color-past-line)]' : 'bg-accent text-on-accent'
          }`}
        >
          Yours
        </span>
      )}
    </>
  )
  const who = own ? null : (
    <span data-who className="truncate">
      {ended && !tall ? '· ' : ''}
      {booking.booked_by}
    </span>
  )
  const meta = 'truncate text-xs font-medium text-ink-secondary'
  // The whole range, or (where it does not fit whole, as in a narrow Week column) the start
  // time alone: useFitContent chooses, so a time is never cut. Both stay in the accessible name.
  const time = (
    <span className={meta}>
      <span data-range>{range}</span>
      <span data-range-start hidden>
        {formatTime(booking.start_at)}
      </span>
    </span>
  )
  const line3 = 'flex min-w-0 items-center gap-1.5 overflow-hidden text-xs font-medium whitespace-nowrap text-ink-secondary'
  const title = (
    <span className={`truncate text-[0.8125rem] leading-[1.125rem] ${ended ? 'font-medium' : 'font-semibold'} ${compact ? 'min-w-[3em] flex-[0_1_auto]' : ''}`}>
      {booking.title}
    </span>
  )

  const state = ended
    ? `${own ? 'bg-past before:w-[3px] before:bg-past-own-edge' : 'bg-past before:bg-transparent'} text-ink-secondary shadow-[inset_0_0_0_1px_var(--color-past-line)] hover:bg-past-hover`
    : own
      ? 'bg-own text-ink before:bg-own-edge hover:bg-own-hover'
      : 'bg-booked text-ink before:bg-booked-edge hover:bg-booked-hover'

  return (
    <button
      type="button"
      data-compact={compact || undefined}
      data-booking={booking.id}
      onClick={onOpen}
      aria-label={`${booking.title}, ${spokenBookingTimes(booking, day)}, ${
        own ? 'your booking' : `booked by ${booking.booked_by}`
      }${ended ? ', ended' : ''}. Show details`}
      className={`absolute inset-x-[3px] z-[3] block min-w-0 overflow-clip rounded-md text-left before:absolute before:inset-y-0 before:left-0 before:w-1 before:content-[''] focus-visible:z-[5] focus-visible:outline-offset-1 ${
        compact ? 'pr-1 pl-[11px]' : 'py-[5px] pr-2 pl-[11px]'
      } ${state}`}
      style={{ top, height }}
    >
      <span
        className={`sticky top-[calc(var(--grid-top,182px)+4px)] flex min-w-0 ${
          compact ? 'h-full flex-row items-center gap-[5px]' : 'flex-col'
        }`}
      >
        {title}
        {compact ? (
          <>
            <span className="flex-none text-xs font-medium whitespace-nowrap text-ink-secondary">
              <span className={narrow ? 'hidden' : 'max-[1099px]:hidden'}>{range}</span>
              <span className={narrow ? '' : 'hidden max-[1099px]:inline'}>{formatTime(booking.start_at)}</span>
            </span>
            {tags}
          </>
        ) : tall ? (
          <>
            {time}
            {(ended || own) && <span className={line3}>{tags}</span>}
            {who && <span className={line3}>{who}</span>}
          </>
        ) : (
          <>
            {time}
            {(ended || own || who) && (
              <span className={line3}>
                {tags}
                {who}
              </span>
            )}
          </>
        )}
      </span>
    </button>
  )
}

/**
 * Show a block's time range only where it fits whole (else its start time), hide a
 * booker's name that does not fit whole, and in 30-minute blocks drop "Yours",
 * then "Ended", until the title and time fit (the state stays visible in the fill and
 * outline, and in the accessible name). Runs when the blocks change, when the calendar
 * changes size (a resize, or being shown again after a session check), and when the
 * web font has loaded; not on every render.
 */
function useFitContent(body: RefObject<HTMLDivElement | null>, content: string) {
  useLayoutEffect(() => {
    const root = body.current
    if (!root) return
    const over = (element: Element | null) => !!element && element.scrollWidth > element.clientWidth + 1
    const fit = () => {
      root.querySelectorAll<HTMLElement>('[data-range]').forEach((range) => {
        const start = range.nextElementSibling as HTMLElement | null
        range.hidden = false
        if (start) start.hidden = true
        if (start && over(range.parentElement)) {
          range.hidden = true
          start.hidden = false
        }
      })
      root.querySelectorAll<HTMLElement>('[data-who]').forEach((name) => {
        name.hidden = false
        if (over(name.parentElement) || over(name)) name.hidden = true
      })
      root.querySelectorAll<HTMLElement>('[data-compact]').forEach((block) => {
        const content = block.firstElementChild
        const title = content?.firstElementChild ?? null
        const tags = ['yours', 'ended']
          .map((tag) => block.querySelector<HTMLElement>(`[data-tag="${tag}"]`))
          .filter((tag): tag is HTMLElement => !!tag)
        tags.forEach((tag) => (tag.hidden = false))
        for (const tag of tags) {
          if (!over(title) && !over(content)) break
          tag.hidden = true
        }
      })
    }
    fit()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => fit()) : null
    observer?.observe(root)
    if (!observer) window.addEventListener('resize', fit)
    const fonts = document.fonts
    fonts?.addEventListener?.('loadingdone', fit)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', fit)
      fonts?.removeEventListener?.('loadingdone', fit)
    }
  }, [body, content])
}
