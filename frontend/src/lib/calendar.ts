/** Pure calendar calculations for the room calendar (Day and Week views). No React, no network. */

import type { Availability, ScheduledBooking } from '../api/types'
import { addDays, formatDay, formatEndTime, formatTime, officeDay, officeMidnight, OFFICE_UTC_OFFSET_MS } from './time'

const MINUTE = 60_000

/** Height of one slot row on the calendar, in pixels (also the CSS variable --row). */
export const ROW_PX = 32

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']

function parts(day: string) {
  const date = new Date(`${day}T00:00:00Z`)
  return { weekday: date.getUTCDay(), date: date.getUTCDate(), month: date.getUTCMonth(), year: date.getUTCFullYear() }
}

/** The Sunday that starts the office week containing `day` (the Kuwait week runs Sunday to Saturday). */
export function weekStart(day: string): string {
  return addDays(day, -parts(day).weekday)
}

/** The seven days of the week containing `day`, Sunday first. */
export function weekDays(day: string): string[] {
  const start = weekStart(day)
  return Array.from({ length: 7 }, (_, index) => addDays(start, index))
}

/** '6 – 12 December 2026'; across months '29 November – 5 December 2026'; across years with both years. */
export function formatWeekRange(day: string): string {
  const days = weekDays(day)
  const first = parts(days[0])
  const last = parts(days[6])
  const end = `${last.date} ${MONTHS[last.month]} ${last.year}`
  if (first.month === last.month && first.year === last.year) return `${first.date} – ${end}`
  return `${first.date} ${MONTHS[first.month]}${first.year !== last.year ? ` ${first.year}` : ''} – ${end}`
}

/** 'Sun 6', for the day columns of the Week view. */
export function formatWeekdayShort(day: string): string {
  const { weekday, date } = parts(day)
  return `${WEEKDAYS[weekday].slice(0, 3)} ${date}`
}

/** 'Sun 6 December', for the accessible name of a day column. */
export function formatDayNoYear(day: string): string {
  const { weekday, date, month } = parts(day)
  return `${WEEKDAYS[weekday].slice(0, 3)} ${date} ${MONTHS[month]}`
}

/** The span the calendar draws: from the earliest window start to the latest window end of the days shown. */
export interface GridSpan {
  start: number // epoch ms
  end: number
  slotMinutes: number
}

/**
 * One time axis for several columns. Each column's window comes from the server
 * (office hours, or the whole day when none are configured); days in the Week view
 * start on different dates, so windows are compared by their time of day.
 * null when no column has a window (a closed day for every room shown).
 */
export function gridSpan(columns: { day: string; data: Availability }[]): (GridSpan & { offsets: Map<string, number> }) | null {
  let startOfDay: number | null = null
  let endOfDay: number | null = null
  let slotMinutes = 30
  const offsets = new Map<string, number>()
  for (const { day, data } of columns) {
    slotMinutes = data.slot_minutes
    if (!data.window) continue
    const midnight = officeMidnight(day)
    const from = Date.parse(data.window.start_at) - midnight
    const to = Date.parse(data.window.end_at) - midnight
    startOfDay = startOfDay === null ? from : Math.min(startOfDay, from)
    endOfDay = endOfDay === null ? to : Math.max(endOfDay, to)
  }
  if (startOfDay === null || endOfDay === null) return null
  // Each column's own day start, so a time of day maps to the same row in every column.
  for (const { day } of columns) offsets.set(day, officeMidnight(day) + startOfDay)
  const firstDay = columns[0].day
  const start = officeMidnight(firstDay) + startOfDay
  return { start, end: start + (endOfDay - startOfDay), slotMinutes, offsets }
}

/** Minutes from the top of the grid to an instant on a column's day. */
export function minutesFromTop(instant: string | number, columnStart: number): number {
  return (new Date(instant).getTime() - columnStart) / MINUTE
}

/**
 * Where the first view opens (the instant at the top edge below the pinned headers),
 * as in the approved design:
 * - the hour about 45 minutes before now, moved earlier to the start of a booking in
 *   progress, as long as now stays in view with an hour of context below it;
 * - a booking that the top edge would cut moves the edge to its start (or to its end
 *   if it began too long ago), so no block is ever shown as a sliver under the headers.
 * `shown` are the booked stretches drawn on screen; `current` those of today's columns.
 * Off today: the start of the first booking shown, or the top of the grid.
 * `latest` is the furthest the page can scroll (late in the day the end of the grid
 * comes into view first): the edge then moves up to the start of any booking it would
 * cut, as long as now stays in view.
 */
export function anchorTime(options: {
  now: number
  gridStart: number
  visibleMinutes: number
  isToday: boolean
  current: { start: number; end: number }[]
  shown: { start: number; end: number }[]
  latest?: number
}): number {
  const { now, gridStart, visibleMinutes, isToday, current, shown, latest = Infinity } = options
  if (!isToday) {
    const first = Math.min(...shown.map((range) => range.start))
    if (!Number.isFinite(first)) return gridStart
    const hour = 60 * MINUTE
    const anchor = Math.min(latest, gridStart + Math.floor((first - gridStart) / hour) * hour)
    return Math.max(gridStart, uncut(anchor, shown, -Infinity))
  }
  const minAnchor = now - Math.max(60, visibleMinutes - 60) * MINUTE
  const hourStart = (at: number) => {
    const offset = OFFICE_UTC_OFFSET_MS
    return Math.floor((at + offset) / (60 * MINUTE)) * 60 * MINUTE - offset
  }
  let anchor = hourStart(now - 45 * MINUTE)
  for (const range of current) {
    if (range.start <= now && now < range.end) anchor = Math.min(anchor, Math.max(range.start, minAnchor))
  }
  for (let pass = 0; pass < 6; pass += 1) {
    for (const range of shown) {
      if (range.start < anchor && anchor < range.end) {
        anchor = range.start >= minAnchor ? range.start : Math.min(range.end, now - 30 * MINUTE)
      }
    }
  }
  if (anchor > latest) anchor = uncut(latest, shown, minAnchor)
  return Math.max(gridStart, anchor)
}

/** Move an edge up to the start of every booking it cuts, never above `floor`. */
function uncut(edge: number, shown: { start: number; end: number }[], floor: number): number {
  let anchor = edge
  for (let pass = 0; pass < 6; pass += 1) {
    for (const range of shown) {
      if (range.start < anchor && anchor < range.end && range.start >= floor) anchor = range.start
    }
  }
  return anchor
}

export type AgendaItem =
  | { kind: 'booking'; start: number; end: number; bookingId: string }
  | { kind: 'free'; start: number; end: number }

/**
 * The day as one list for the phone agenda: the server's intervals in order
 * (bookings and the free stretches between them, within the window). Neighbouring
 * free intervals are merged.
 */
export function agendaItems(data: Availability): AgendaItem[] {
  const items: AgendaItem[] = []
  for (const interval of data.intervals) {
    const start = Date.parse(interval.start_at)
    const end = Date.parse(interval.end_at)
    if (interval.status === 'booked' && interval.booking_id) {
      items.push({ kind: 'booking', start, end, bookingId: interval.booking_id })
      continue
    }
    const last = items[items.length - 1]
    if (last?.kind === 'free' && last.end === start) last.end = end
    else items.push({ kind: 'free', start, end })
  }
  return items
}

/**
 * Where an agenda row's times start on screen. A free stretch under way on today
 * starts at the current time, e.g. "11:45 – 13:00" rather than "00:00 – 13:00", since
 * the earlier part of it has passed. Display only: the times that can be booked still
 * come from bookableRanges, on half-hour boundaries. Bookings keep their own times.
 */
export function agendaShownStart(item: AgendaItem, now: number, isToday: boolean): number {
  return item.kind === 'free' && isToday && item.start <= now && now < item.end ? now : item.start
}

/**
 * A booking's own times, as the desktop block and its accessible name show them: one that
 * began on an earlier day (or ends on a later one) names that day instead of a clipped
 * 00:00 or midnight, e.g. "Sat 5 22:00 – 02:00".
 */
export function bookingTimes(booking: Pick<ScheduledBooking, 'start_at' | 'end_at'>, day: string): string {
  const startDay = officeDay(Date.parse(booking.start_at))
  const endDay = officeDay(Date.parse(booking.end_at) - 1)
  const start = startDay === day ? formatTime(booking.start_at) : `${formatWeekdayShort(startDay)} ${formatTime(booking.start_at)}`
  const end = endDay === day ? formatEndTime(booking.end_at) : `${formatWeekdayShort(endDay)} ${formatEndTime(booking.end_at)}`
  return `${start} – ${end}`
}

/**
 * The same times for a screen reader, as accessible names say them: "10:00 to 11:30"
 * within the day; a booking that began on an earlier day (or ends on a later one) names
 * that day in full, e.g. "Saturday 5 December 2026 at 22:00 to 02:00", so an overnight
 * booking is never read as if it ran backwards within one day.
 */
export function spokenBookingTimes(booking: Pick<ScheduledBooking, 'start_at' | 'end_at'>, day: string): string {
  const startDay = officeDay(Date.parse(booking.start_at))
  const endDay = officeDay(Date.parse(booking.end_at) - 1)
  const start = startDay === day ? formatTime(booking.start_at) : `${formatDay(startDay)} at ${formatTime(booking.start_at)}`
  const end = endDay === day ? formatEndTime(booking.end_at) : `${formatDay(endDay)} at ${formatEndTime(booking.end_at)}`
  return `${start} to ${end}`
}
