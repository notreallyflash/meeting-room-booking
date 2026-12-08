/**
 * Date and time helpers. Everything the employee sees is in the office time
 * zone, whatever time zone their device is set to.
 *
 * Two kinds of value are used:
 * - a calendar day, as a 'YYYY-MM-DD' string in the office time zone;
 * - an instant, as an ISO string with an offset (what the API sends and accepts).
 */

/** Must match OFFICE_TIMEZONE in the backend configuration. */
export const OFFICE_TIME_ZONE = 'Asia/Kuwait'

const MINUTE = 60_000

/**
 * The office time zone's UTC offset, for the calendar grid's arithmetic (where midnight and
 * the whole hours fall). Asia/Kuwait is UTC+03:00 all year: it has had no daylight saving
 * since 2007. Display and day boundaries elsewhere use Intl with OFFICE_TIME_ZONE; only the
 * grid uses this fixed offset, and time.test.ts checks that the two agree. If
 * OFFICE_TIME_ZONE ever becomes a zone with daylight saving, the grid needs per-day offsets.
 */
export const OFFICE_UTC_OFFSET = '+03:00'
export const OFFICE_UTC_OFFSET_MS = 3 * 60 * MINUTE

/** The instant the office day `day` (YYYY-MM-DD) begins: its midnight, as epoch ms. */
export function officeMidnight(day: string): number {
  return Date.parse(`${day}T00:00:00${OFFICE_UTC_OFFSET}`)
}

const dayFormat = new Intl.DateTimeFormat('en-CA', {
  timeZone: OFFICE_TIME_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

const timeFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: OFFICE_TIME_ZONE,
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

const longDayFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC', // applied to a day string parsed as UTC midnight, so no shifting
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  year: 'numeric',
})

const shortDayFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})

function toDate(instant: string | number | Date): Date {
  return instant instanceof Date ? instant : new Date(instant)
}

/** The office calendar day containing an instant, as YYYY-MM-DD. */
export function officeDay(instant: string | number | Date): string {
  return dayFormat.format(toDate(instant))
}

export function today(): string {
  return officeDay(Date.now())
}

/** Office wall-clock time of an instant, as 24-hour HH:MM. */
export function formatTime(instant: string | number | Date): string {
  return timeFormat.format(toDate(instant))
}

/**
 * An end time for display. An end exactly at 00:00 is the close of the day, so it
 * reads "midnight": "17:00 – 00:00" looks like it runs backwards. Display only;
 * the instant itself is unchanged.
 */
export function formatEndTime(instant: string | number | Date): string {
  const time = formatTime(instant)
  return time === '00:00' ? 'midnight' : time
}

/** '13:30 – 15:00', or '17:00 – midnight'. A start at 00:00 stays '00:00'. */
export function formatTimeRange(start: string | number, end: string | number): string {
  return `${formatTime(start)} – ${formatEndTime(end)}`
}

/** 'Booked: Team sync, Sun 6 Dec 2026, 13:00 – 14:00.' for notifications. */
export function describeBooking(
  prefix: string,
  booking: { title: string; start_at: string; end_at: string },
): string {
  const day = formatDayShort(officeDay(booking.start_at))
  return `${prefix}: ${booking.title}, ${day}, ${formatTimeRange(booking.start_at, booking.end_at)}.`
}

/** 'Sunday 6 December 2026' */
export function formatDay(day: string): string {
  return longDayFormat.format(new Date(`${day}T00:00:00Z`)).replace(',', '')
}

/** 'Sun 6 Dec 2026' */
export function formatDayShort(day: string): string {
  return shortDayFormat.format(new Date(`${day}T00:00:00Z`)).replace(',', '')
}

export function isValidDay(value: string | null | undefined): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const parsed = new Date(`${value}T00:00:00Z`)
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value
}

export function addDays(day: string, count: number): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + count)
  return date.toISOString().slice(0, 10)
}

/** Minutes between two instants. */
export function minutesBetween(start: string | number, end: string | number): number {
  return Math.round((toDate(end).getTime() - toDate(start).getTime()) / MINUTE)
}

/** '30 min', '1 h', '1 h 30 min' */
export function formatDuration(minutes: number): string {
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  if (hours === 0) return `${rest} min`
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`
}

/**
 * An instant as an ISO string for the API. Always carries an offset ('Z'),
 * never a bare local time.
 */
export function toApiInstant(epochMs: number): string {
  return new Date(epochMs).toISOString()
}

/** Every slot boundary from start to end inclusive, as epoch milliseconds. */
export function slotBoundaries(start: string, end: string, slotMinutes: number): number[] {
  const boundaries: number[] = []
  const last = toDate(end).getTime()
  for (let at = toDate(start).getTime(); at <= last; at += slotMinutes * MINUTE) {
    boundaries.push(at)
  }
  return boundaries
}
