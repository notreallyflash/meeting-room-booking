import { describe, expect, test } from 'vitest'
import type { Availability, Interval } from '../api/types'
import {
  agendaItems,
  agendaShownStart,
  anchorTime,
  bookingTimes,
  formatDayNoYear,
  formatWeekdayShort,
  formatWeekRange,
  gridSpan,
  minutesFromTop,
  spokenBookingTimes,
  weekDays,
  weekStart,
} from './calendar'
import { formatTimeRange } from './time'

/** Kuwait wall-clock time on a day, in epoch ms. */
const t = (day: string, time: string) => Date.parse(`${day}T${time}:00+03:00`)
const iso = (day: string, time: string) => `${day}T${time}:00+03:00`
const MIN = 60_000
const DAY = '2026-12-06'

function availability(day: string, window: [string, string] | null, intervals: Interval[] = []): Availability {
  return {
    date: day,
    timezone: 'Asia/Kuwait',
    room_name: 'HQ Meeting Room',
    slot_minutes: 30,
    is_working_day: window !== null,
    window: window && {
      start_at: iso(day, window[0]),
      // 24:00 is the next day's midnight
      end_at: window[1] === '24:00' ? new Date(t(day, '00:00') + 24 * 60 * MIN).toISOString() : iso(day, window[1]),
    },
    intervals,
    bookings: [],
  }
}

describe('weeks and dates', () => {
  test('the office week runs Sunday to Saturday', () => {
    expect(weekStart('2026-12-06')).toBe('2026-12-06') // a Sunday is its own week start
    expect(weekStart('2026-12-12')).toBe('2026-12-06') // Saturday
    expect(weekDays('2026-12-09')).toEqual(['2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-12'])
  })

  test('weeks across a month and a year boundary', () => {
    expect(weekStart('2026-12-01')).toBe('2026-11-29')
    expect(weekStart('2027-01-01')).toBe('2026-12-27') // Friday of the week spanning the new year
    expect(weekDays('2027-01-01')[6]).toBe('2027-01-02')
    expect(weekStart('2028-03-01')).toBe('2028-02-27') // a leap year: 29 February is in the week
    expect(weekDays('2028-03-01')).toContain('2028-02-29')
  })

  test('week ranges name the month and year once, or both when they differ', () => {
    expect(formatWeekRange('2026-12-08')).toBe('6 – 12 December 2026')
    expect(formatWeekRange('2026-12-01')).toBe('29 November – 5 December 2026')
    expect(formatWeekRange('2026-12-31')).toBe('27 December 2026 – 2 January 2027')
  })

  test('short day names for the Week view', () => {
    expect(formatWeekdayShort('2026-12-06')).toBe('Sun 6')
    expect(formatDayNoYear('2027-01-02')).toBe('Sat 2 January')
  })
})

describe('gridSpan', () => {
  test('one column: the server’s window as it is', () => {
    const span = gridSpan([{ day: DAY, data: availability(DAY, ['08:00', '18:00']) }])!
    expect(span.start).toBe(t(DAY, '08:00'))
    expect(span.end).toBe(t(DAY, '18:00'))
    expect(span.slotMinutes).toBe(30)
  })

  test('no office hours configured: the whole day, midnight to midnight', () => {
    const span = gridSpan([{ day: DAY, data: availability(DAY, ['00:00', '24:00']) }])!
    expect(span.start).toBe(t(DAY, '00:00'))
    expect(span.end - span.start).toBe(24 * 60 * MIN)
    expect(span.end).toBe(t('2026-12-07', '00:00'))
  })

  test('a week: the union of the days’ windows by time of day, closed days included, each day on its own date', () => {
    const days = ['2026-12-06', '2026-12-07', '2026-12-08']
    const span = gridSpan([
      { day: days[0], data: availability(days[0], ['09:00', '17:00']) },
      { day: days[1], data: availability(days[1], ['08:00', '18:00']) },
      { day: days[2], data: availability(days[2], null) }, // closed
    ])!
    expect(span.start).toBe(t(days[0], '08:00'))
    expect(span.end).toBe(t(days[0], '18:00'))
    // The same time of day is the same row in every column, including the closed day's.
    for (const day of days) {
      expect(span.offsets.get(day)).toBe(t(day, '08:00'))
      expect(minutesFromTop(iso(day, '10:30'), span.offsets.get(day)!)).toBe(150)
    }
  })

  test('every column closed: nothing to draw', () => {
    expect(gridSpan([{ day: DAY, data: availability(DAY, null) }])).toBeNull()
  })
})

describe('anchorTime (where the calendar opens)', () => {
  const base = { gridStart: t(DAY, '08:00'), visibleMinutes: 600, isToday: true, current: [], shown: [] }

  test('early: never above the top of the grid', () => {
    expect(anchorTime({ ...base, now: t(DAY, '08:20') })).toBe(t(DAY, '08:00'))
    expect(anchorTime({ ...base, now: t(DAY, '06:10') })).toBe(t(DAY, '08:00')) // before opening
  })

  test('midday: the hour about 45 minutes before now', () => {
    expect(anchorTime({ ...base, now: t(DAY, '13:47') })).toBe(t(DAY, '13:00'))
    expect(anchorTime({ ...base, now: t(DAY, '13:40') })).toBe(t(DAY, '12:00'))
  })

  test('a booking in progress is shown from its start', () => {
    const range = { start: t(DAY, '12:00'), end: t(DAY, '14:30') }
    expect(anchorTime({ ...base, now: t(DAY, '13:47'), current: [range], shown: [range] })).toBe(t(DAY, '12:00'))
  })

  test('a booking the top edge would cut moves the edge to its start (no sliver)', () => {
    const range = { start: t(DAY, '12:30'), end: t(DAY, '13:30') }
    expect(anchorTime({ ...base, now: t(DAY, '14:10'), shown: [range] })).toBe(t(DAY, '12:30'))
  })

  test('a booking that began too long ago moves the edge to its end instead, keeping now in view', () => {
    const range = { start: t(DAY, '08:00'), end: t(DAY, '13:30') }
    const anchor = anchorTime({ ...base, visibleMinutes: 120, now: t(DAY, '14:10'), shown: [range] })
    expect(anchor).toBe(t(DAY, '13:30'))
  })

  test('chained bookings are all kept whole', () => {
    const shown = [
      { start: t(DAY, '12:00'), end: t(DAY, '13:15') },
      { start: t(DAY, '11:30'), end: t(DAY, '12:30') },
    ]
    expect(anchorTime({ ...base, now: t(DAY, '13:50'), shown })).toBe(t(DAY, '11:30'))
  })

  test('late in the day: the page cannot scroll past `latest`; the edge then moves up off any booking it cuts', () => {
    const range = { start: t(DAY, '16:00'), end: t(DAY, '17:00') }
    expect(anchorTime({ ...base, now: t(DAY, '17:50'), shown: [range], latest: t(DAY, '16:30') })).toBe(t(DAY, '16:00'))
    expect(anchorTime({ ...base, now: t(DAY, '17:50'), shown: [], latest: t(DAY, '16:30') })).toBe(t(DAY, '16:30')) // nothing to cut: the limit itself
  })

  test('around midnight on a whole-day grid', () => {
    const whole = { ...base, gridStart: t(DAY, '00:00') }
    expect(anchorTime({ ...whole, now: t(DAY, '00:20') })).toBe(t(DAY, '00:00')) // 45 minutes earlier is yesterday
    expect(anchorTime({ ...whole, now: t(DAY, '23:50') })).toBe(t(DAY, '23:00'))
  })

  test('another day: the hour of the first booking shown, or the top of the grid', () => {
    const other = { ...base, isToday: false, now: t('2026-12-05', '09:00') }
    expect(anchorTime({ ...other, shown: [{ start: t(DAY, '10:45'), end: t(DAY, '11:15') }] })).toBe(t(DAY, '10:00'))
    expect(anchorTime({ ...other, shown: [] })).toBe(t(DAY, '08:00'))
    // A booking at 09:30 – 10:30 would be cut by the 10:00 edge of a later one: the edge moves up.
    const shown = [
      { start: t(DAY, '10:15'), end: t(DAY, '11:00') },
      { start: t(DAY, '09:30'), end: t(DAY, '10:30') },
    ]
    expect(anchorTime({ ...other, shown })).toBe(t(DAY, '09:00'))
  })
})

describe('agendaItems', () => {
  test('bookings in order, with neighbouring free stretches merged', () => {
    const data = availability(DAY, ['08:00', '18:00'], [
      { start_at: iso(DAY, '08:00'), end_at: iso(DAY, '09:00'), status: 'free', booking_id: null },
      { start_at: iso(DAY, '09:00'), end_at: iso(DAY, '10:00'), status: 'free', booking_id: null },
      { start_at: iso(DAY, '10:00'), end_at: iso(DAY, '11:00'), status: 'booked', booking_id: 'b1' },
      { start_at: iso(DAY, '11:00'), end_at: iso(DAY, '18:00'), status: 'free', booking_id: null },
    ])
    expect(agendaItems(data)).toEqual([
      { kind: 'free', start: t(DAY, '08:00'), end: t(DAY, '10:00') },
      { kind: 'booking', start: t(DAY, '10:00'), end: t(DAY, '11:00'), bookingId: 'b1' },
      { kind: 'free', start: t(DAY, '11:00'), end: t(DAY, '18:00') },
    ])
  })
})

describe('agendaShownStart (a free stretch under way starts now on screen)', () => {
  const free = (start: string, end: string, day = DAY) => ({
    kind: 'free' as const,
    start: t(day, start),
    end: end === '24:00' ? t(day, '00:00') + 24 * 60 * MIN : t(day, end),
  })
  /** The row's times as the phone agenda shows them. */
  const shown = (item: ReturnType<typeof free>, now: number, isToday = true) =>
    formatTimeRange(agendaShownStart(item, now, isToday), item.end)

  test('a free stretch that began before now starts at the current time, not at midnight', () => {
    expect(shown(free('00:00', '13:00'), t(DAY, '11:45'))).toBe('11:45 – 13:00')
  })

  test('the original boundaries are untouched: only the shown start changes', () => {
    const item = free('00:00', '13:00')
    agendaShownStart(item, t(DAY, '11:45'), true)
    expect(item).toEqual(free('00:00', '13:00'))
  })

  test('a free stretch that begins later keeps its own start', () => {
    expect(shown(free('14:00', '16:00'), t(DAY, '11:45'))).toBe('14:00 – 16:00')
  })

  test('a free stretch beginning exactly now shows now, which is its start', () => {
    expect(shown(free('11:30', '13:00'), t(DAY, '11:30'))).toBe('11:30 – 13:00')
  })

  test('a booking in progress keeps its own times', () => {
    const booking = { kind: 'booking' as const, start: t(DAY, '11:00'), end: t(DAY, '12:30'), bookingId: 'b1' }
    expect(agendaShownStart(booking, t(DAY, '11:45'), true)).toBe(t(DAY, '11:00'))
  })

  test('availability ending later today runs from now to its end', () => {
    expect(shown(free('08:00', '18:00'), t(DAY, '15:10'))).toBe('15:10 – 18:00')
  })

  test('after closing time nothing is under way: an ended stretch keeps its times', () => {
    expect(shown(free('11:00', '18:00'), t(DAY, '19:00'))).toBe('11:00 – 18:00')
    expect(shown(free('11:00', '18:00'), t(DAY, '18:00'))).toBe('11:00 – 18:00') // ends at 18:00 exactly
  })

  test('a free stretch running to midnight starts now and still ends at midnight', () => {
    expect(shown(free('22:00', '24:00'), t(DAY, '23:30'))).toBe('23:30 – midnight')
  })

  test('the whole day free: from now to midnight', () => {
    expect(shown(free('00:00', '24:00'), t(DAY, '09:05'))).toBe('09:05 – midnight')
  })

  test('another day (a past date, a later date, a closed day) is never clipped', () => {
    expect(shown(free('00:00', '13:00'), t(DAY, '11:45'), false)).toBe('00:00 – 13:00')
  })
})

describe('spokenBookingTimes (the same times in an accessible name)', () => {
  test('within the day: just the times', () => {
    expect(spokenBookingTimes({ start_at: iso(DAY, '10:00'), end_at: iso(DAY, '11:30') }, DAY)).toBe('10:00 to 11:30')
  })

  test('ending at midnight stays on the day', () => {
    expect(spokenBookingTimes({ start_at: iso(DAY, '22:00'), end_at: iso('2026-12-07', '00:00') }, DAY)).toBe('22:00 to midnight')
  })

  test('across midnight: the other day is named in full on either day', () => {
    const booking = { start_at: iso('2026-12-05', '22:00'), end_at: iso(DAY, '02:00') }
    expect(spokenBookingTimes(booking, DAY)).toBe('Saturday 5 December 2026 at 22:00 to 02:00')
    expect(spokenBookingTimes(booking, '2026-12-05')).toBe('22:00 to Sunday 6 December 2026 at 02:00')
  })

  test('across a year boundary the year is said', () => {
    const booking = { start_at: iso('2026-12-31', '23:00'), end_at: iso('2027-01-01', '01:00') }
    expect(spokenBookingTimes(booking, '2027-01-01')).toBe('Thursday 31 December 2026 at 23:00 to 01:00')
  })
})

describe('bookingTimes (a booking’s own times on a day it touches)', () => {
  test('within the day', () => {
    expect(bookingTimes({ start_at: iso(DAY, '10:00'), end_at: iso(DAY, '11:30') }, DAY)).toBe('10:00 – 11:30')
  })

  test('ending at midnight', () => {
    expect(bookingTimes({ start_at: iso(DAY, '22:00'), end_at: iso('2026-12-07', '00:00') }, DAY)).toBe('22:00 – midnight')
  })

  test('across midnight: the other day is named, never a clipped 00:00', () => {
    const booking = { start_at: iso('2026-12-05', '22:00'), end_at: iso(DAY, '02:00') }
    expect(bookingTimes(booking, DAY)).toBe('Sat 5 22:00 – 02:00')
    expect(bookingTimes(booking, '2026-12-05')).toBe('22:00 – Sun 6 02:00')
  })

  test('across a year boundary', () => {
    expect(bookingTimes({ start_at: iso('2026-12-31', '23:00'), end_at: iso('2027-01-01', '01:00') }, '2027-01-01')).toBe('Thu 31 23:00 – 01:00')
  })
})
