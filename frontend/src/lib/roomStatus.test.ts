import { describe, expect, test } from 'vitest'
import type { Availability, Interval } from '../api/types'
import { roomStatus } from './roomStatus'
import { bookableRanges } from './schedule'

const DAY = '2026-12-06'
const at = (time: string) => (time === '24:00' ? '2026-12-07T00:00:00+03:00' : `${DAY}T${time}:00+03:00`)
const ms = (time: string) => Date.parse(at(time))

/** A whole-day window (as with no office hours), from [start, end, status] triples. */
function day(...spans: [string, string, 'free' | 'booked'][]): Availability {
  return {
    date: DAY,
    timezone: 'Asia/Kuwait',
    room_name: 'Room',
    slot_minutes: 30,
    is_working_day: true,
    window: { start_at: at('00:00'), end_at: at('24:00') },
    bookings: [],
    intervals: spans.map(
      ([start, end, status], index): Interval => ({
        start_at: at(start),
        end_at: at(end),
        status,
        booking_id: status === 'booked' ? `b${index}` : null,
      }),
    ),
  }
}

/** The status exactly as the page computes it: from the same bookable ranges. */
function statusAt(data: Availability, time: string, isToday = true) {
  return roomStatus(data, bookableRanges(data, ms(time)), ms(time), isToday)
}

describe('room status while the room is in use', () => {
  test('back-to-back bookings: booked until the last of them ends', () => {
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '15:00', 'booked'], ['15:00', '24:00', 'free'])

    expect(statusAt(data, '12:22')).toEqual({ tone: 'busy', label: 'Booked until 15:00' })
  })

  test('three bookings in a row are followed to the end', () => {
    const data = day(
      ['00:00', '09:00', 'free'],
      ['09:00', '10:00', 'booked'],
      ['10:00', '10:30', 'booked'],
      ['10:30', '12:00', 'booked'],
      ['12:00', '24:00', 'free'],
    )

    expect(statusAt(data, '10:10').label).toBe('Booked until 12:00')
  })

  test('a gap between bookings ends the stretch: booked only until the gap', () => {
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '13:30', 'free'], ['13:30', '15:00', 'booked'], ['15:00', '24:00', 'free'])

    expect(statusAt(data, '12:22').label).toBe('Booked until 13:00')
  })

  test('a gap too short to book is skipped: booked until the next time that can be booked', () => {
    // 13:00-13:15 is free but shorter than one 30-minute slot.
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '13:15', 'free'], ['13:15', '14:00', 'booked'], ['14:00', '24:00', 'free'])

    expect(statusAt(data, '12:22').label).toBe('Booked until 14:00')
  })

  test('booked to the end of the day reads "midnight"', () => {
    const data = day(['00:00', '22:00', 'free'], ['22:00', '23:00', 'booked'], ['23:00', '24:00', 'booked'])

    expect(statusAt(data, '22:30').label).toBe('Booked until midnight')
  })
})

describe('room status while the room is free', () => {
  test('free now: free until the next booking', () => {
    const data = day(['00:00', '13:00', 'free'], ['13:00', '14:00', 'booked'], ['14:00', '24:00', 'free'])

    expect(statusAt(data, '12:05')).toEqual({ tone: 'available', label: 'Free until 13:00' })
  })

  test('today, in a free gap too short to book: free from the next time that can be booked', () => {
    // 12:00-12:15 is free but shorter than one slot; the room is booked 12:15-13:00.
    const data = day(['00:00', '12:00', 'booked'], ['12:00', '12:15', 'free'], ['12:15', '13:00', 'booked'], ['13:00', '24:00', 'free'])

    expect(statusAt(data, '12:05')).toEqual({ tone: 'available', label: 'Free from 13:00' })
  })

  test('another day: the first time that can be booked', () => {
    const data = day(['00:00', '08:00', 'booked'], ['08:00', '24:00', 'free'])

    expect(statusAt(data, '07:00', false)).toEqual({ tone: 'available', label: 'Free from 08:00' })
  })

  test('nothing left to book: fully booked', () => {
    const data = day(['00:00', '12:00', 'free'], ['12:00', '24:00', 'booked'])

    expect(statusAt(data, '13:00', false)).toEqual({ tone: 'neutral', label: 'Fully booked' })
  })
})

/** Office hours 08:00-18:00, from [start, end, status] triples inside them. */
function officeDay(...spans: [string, string, 'free' | 'booked'][]): Availability {
  return { ...day(...spans), window: { start_at: at('08:00'), end_at: at('18:00') } }
}

describe('a room that is closed is not "Fully booked"', () => {
  test('today, after office hours: closed for today', () => {
    const data = officeDay(['08:00', '18:00', 'free'])

    expect(statusAt(data, '18:30')).toEqual({ tone: 'neutral', label: 'Closed for today' })
  })

  test('today, after office hours with the day booked: closed, not fully booked', () => {
    const data = officeDay(['08:00', '18:00', 'booked'])

    expect(statusAt(data, '19:00')).toEqual({ tone: 'neutral', label: 'Closed for today' })
  })

  test('today, once the last slot has begun: no time can be booked any more, so closed', () => {
    const data = officeDay(['08:00', '18:00', 'free'])

    expect(statusAt(data, '17:40').label).toBe('Closed for today')
    // At 17:30 exactly the last slot can still be booked.
    expect(statusAt(data, '17:30')).toEqual({ tone: 'available', label: 'Free until 18:00' })
  })

  test('today, before office hours: free from the opening time, not closed', () => {
    const data = officeDay(['08:00', '18:00', 'free'])

    expect(statusAt(data, '07:00')).toEqual({ tone: 'available', label: 'Free from 08:00' })
  })

  test('today, inside office hours with the rest of the day taken: still fully booked', () => {
    // 09:00-09:15 is free but shorter than one slot; the room is booked from 09:15 to closing.
    const data = officeDay(['08:00', '09:00', 'booked'], ['09:00', '09:15', 'free'], ['09:15', '18:00', 'booked'])

    expect(statusAt(data, '09:05')).toEqual({ tone: 'neutral', label: 'Fully booked' })
  })

  test('today, booked up to closing time: booked until 18:00 while in use, closed afterwards', () => {
    const data = officeDay(['08:00', '12:00', 'free'], ['12:00', '18:00', 'booked'])

    expect(statusAt(data, '13:00')).toEqual({ tone: 'busy', label: 'Booked until 18:00' })
    expect(statusAt(data, '18:00').label).toBe('Closed for today')
  })

  test('with no office hours (a whole-day window), late at night: closed for today', () => {
    const data = day(['00:00', '24:00', 'free'])

    expect(statusAt(data, '23:45').label).toBe('Closed for today')
  })

  test('another day is never "closed for today"', () => {
    const data = officeDay(['08:00', '18:00', 'booked'])

    expect(statusAt(data, '19:00', false)).toEqual({ tone: 'neutral', label: 'Fully booked' })
  })
})
