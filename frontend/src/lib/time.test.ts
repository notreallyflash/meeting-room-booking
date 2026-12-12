import { describe, expect, test, vi } from 'vitest'
import { bookableRanges, defaultEnd, endOptions, startOptions } from './schedule'
import {
  addDays,
  describeBooking,
  formatDay,
  formatDayShort,
  formatDuration,
  formatEndTime,
  formatTime,
  formatTimeRange,
  isValidDay,
  officeDay,
  officeMidnight,
  OFFICE_UTC_OFFSET,
  OFFICE_UTC_OFFSET_MS,
  toApiInstant,
  today,
} from './time'
import type { Availability } from '../api/types'

const HOUR = 3_600_000

describe('office time', () => {
  test('times are shown in Kuwait time whatever offset the instant is written in', () => {
    expect(formatTime('2026-12-06T10:00:00+03:00')).toBe('10:00')
    expect(formatTime('2026-12-06T07:00:00Z')).toBe('10:00')
    expect(formatTime('2026-12-06T02:00:00-05:00')).toBe('10:00')
    expect(formatTime('2026-12-06T21:00:00Z')).toBe('00:00')
  })

  test('the office day rolls over at Kuwait midnight, not UTC midnight', () => {
    expect(officeDay('2026-12-06T20:59:00Z')).toBe('2026-12-06')
    expect(officeDay('2026-12-06T21:00:00Z')).toBe('2026-12-07')
  })

  test('today follows the office time zone', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-06T22:30:00Z')) // already the 7th in Kuwait
    expect(today()).toBe('2026-12-07')
  })

  test('days are formatted without shifting', () => {
    expect(formatDay('2026-12-06')).toBe('Sunday 6 December 2026')
    expect(formatDayShort('2026-12-06')).toBe('Sun 6 Dec 2026')
  })

  test('day arithmetic crosses months and years', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
  })

  test('only real calendar days are valid', () => {
    expect(isValidDay('2026-12-06')).toBe(true)
    expect(isValidDay('2026-02-30')).toBe(false)
    expect(isValidDay('06/12/2026')).toBe(false)
    expect(isValidDay('')).toBe(false)
    expect(isValidDay(null)).toBe(false)
  })

  test('instants sent to the API always carry an offset', () => {
    const sent = toApiInstant(Date.parse('2026-12-06T10:00:00+03:00'))

    expect(sent).toBe('2026-12-06T07:00:00.000Z')
    expect(sent).toMatch(/(Z|[+-]\d{2}:\d{2})$/)
  })

  test('durations read naturally', () => {
    expect(formatDuration(30)).toBe('30 min')
    expect(formatDuration(60)).toBe('1 h')
    expect(formatDuration(90)).toBe('1 h 30 min')
  })
})

describe('the fixed office offset the calendar grid uses', () => {
  // Days around the year (and either side of the dates other zones change their clocks):
  // Intl with OFFICE_TIME_ZONE must put officeMidnight(day) at 00:00 on that same day.
  test.each(['2026-01-01', '2026-03-29', '2026-06-30', '2026-10-25', '2026-12-31', '2027-03-28', '2027-12-31'])(
    '%s starts at 00:00 office time',
    (day) => {
      expect(OFFICE_UTC_OFFSET).toBe('+03:00')
      expect(officeDay(officeMidnight(day))).toBe(day)
      expect(formatTime(officeMidnight(day))).toBe('00:00')
      expect(officeMidnight(day)).toBe(Date.parse(`${day}T00:00:00Z`) - OFFICE_UTC_OFFSET_MS)
    },
  )
})

describe('bookable time', () => {
  const at = (time: string) => Date.parse(`2026-12-06T${time}:00+03:00`)
  const day: Availability = {
    date: '2026-12-06',
    timezone: 'Asia/Kuwait',
    room_name: 'Room',
    slot_minutes: 30,
    is_working_day: true,
    window: { start_at: '2026-12-06T08:00:00+03:00', end_at: '2026-12-06T18:00:00+03:00' },
    bookings: [],
    intervals: [
      { start_at: '2026-12-06T08:00:00+03:00', end_at: '2026-12-06T10:00:00+03:00', status: 'free', booking_id: null },
      { start_at: '2026-12-06T10:00:00+03:00', end_at: '2026-12-06T11:00:00+03:00', status: 'booked', booking_id: 'b1' },
      { start_at: '2026-12-06T11:00:00+03:00', end_at: '2026-12-06T18:00:00+03:00', status: 'free', booking_id: null },
    ],
  }

  test('before the day starts, every free interval is bookable', () => {
    expect(bookableRanges(day, at('06:00'))).toEqual([
      { start: at('08:00'), end: at('10:00') },
      { start: at('11:00'), end: at('18:00') },
    ])
  })

  test('time already past is removed and the start is rounded up to the next slot', () => {
    expect(bookableRanges(day, at('09:10'))).toEqual([
      { start: at('09:30'), end: at('10:00') },
      { start: at('11:00'), end: at('18:00') },
    ])
  })

  test('a free stretch too short for one slot is dropped', () => {
    expect(bookableRanges(day, at('09:40'))).toEqual([{ start: at('11:00'), end: at('18:00') }])
  })

  test('nothing is bookable after the window or on a non-working day', () => {
    expect(bookableRanges(day, at('18:00'))).toEqual([])
    expect(bookableRanges({ ...day, window: null, is_working_day: false, intervals: [] }, 0)).toEqual([])
  })

  test('start options are the slot starts inside free time', () => {
    const starts = startOptions(bookableRanges(day, at('06:00')), 30)

    expect(starts.slice(0, 5).map(formatTime)).toEqual(['08:00', '08:30', '09:00', '09:30', '11:00'])
    expect(starts).not.toContain(at('10:00'))
    expect(starts).not.toContain(at('18:00'))
  })

  test('end options stop at the next booking', () => {
    const ranges = bookableRanges(day, at('06:00'))

    expect(endOptions(ranges, at('09:00'), 30).map(formatTime)).toEqual(['09:30', '10:00'])
    expect(endOptions(ranges, at('17:30'), 30).map(formatTime)).toEqual(['18:00'])
    expect(endOptions(ranges, at('10:00'), 30)).toEqual([])
  })

  test('the default length is one hour, or less when the room is not free that long', () => {
    const ranges = bookableRanges(day, at('06:00'))

    expect(defaultEnd(endOptions(ranges, at('11:00'), 30), at('11:00'))).toBe(at('11:00') + HOUR)
    expect(defaultEnd(endOptions(ranges, at('09:30'), 30), at('09:30'))).toBe(at('10:00'))
    expect(defaultEnd([], at('10:00'))).toBeNull()
  })
})

describe('end times at the close of the day', () => {
  test('an end exactly at 00:00 reads "midnight"; a start at 00:00 does not', () => {
    // 21:00 UTC is 00:00 in Kuwait.
    expect(formatEndTime('2026-12-06T21:00:00Z')).toBe('midnight')
    expect(formatEndTime('2026-12-06T14:00:00Z')).toBe('17:00')
    expect(formatTimeRange('2026-12-06T14:00:00Z', '2026-12-06T21:00:00Z')).toBe('17:00 – midnight')
    expect(formatTimeRange('2026-12-05T21:00:00Z', '2026-12-06T06:00:00Z')).toBe('00:00 – 09:00')
  })

  test('notifications name the booking, its date and its time', () => {
    expect(
      describeBooking('Booked', {
        title: 'Team sync',
        start_at: '2026-12-06T13:00:00+03:00',
        end_at: '2026-12-06T14:00:00+03:00',
      }),
    ).toBe('Booked: Team sync, Sun 6 Dec 2026, 13:00 – 14:00.')
  })
})
