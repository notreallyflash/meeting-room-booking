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
  test('back-to-back bookings: in use until the last of them ends', () => {
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '15:00', 'booked'], ['15:00', '24:00', 'free'])

    expect(statusAt(data, '12:22')).toEqual({ tone: 'busy', label: 'In use until 15:00' })
  })

  test('three bookings in a row are followed to the end', () => {
    const data = day(
      ['00:00', '09:00', 'free'],
      ['09:00', '10:00', 'booked'],
      ['10:00', '10:30', 'booked'],
      ['10:30', '12:00', 'booked'],
      ['12:00', '24:00', 'free'],
    )

    expect(statusAt(data, '10:10').label).toBe('In use until 12:00')
  })

  test('a gap between bookings ends the stretch: in use only until the gap', () => {
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '13:30', 'free'], ['13:30', '15:00', 'booked'], ['15:00', '24:00', 'free'])

    expect(statusAt(data, '12:22').label).toBe('In use until 13:00')
  })

  test('a gap too short to book is skipped: in use until the next time that can be booked', () => {
    // 13:00-13:15 is free but shorter than one 30-minute slot.
    const data = day(['00:00', '11:30', 'free'], ['11:30', '13:00', 'booked'], ['13:00', '13:15', 'free'], ['13:15', '14:00', 'booked'], ['14:00', '24:00', 'free'])

    expect(statusAt(data, '12:22').label).toBe('In use until 14:00')
  })

  test('booked to the end of the day reads "midnight"', () => {
    const data = day(['00:00', '22:00', 'free'], ['22:00', '23:00', 'booked'], ['23:00', '24:00', 'booked'])

    expect(statusAt(data, '22:30').label).toBe('In use until midnight')
  })
})

describe('room status while the room is free', () => {
  test('free now: available until the next booking', () => {
    const data = day(['00:00', '13:00', 'free'], ['13:00', '14:00', 'booked'], ['14:00', '24:00', 'free'])

    expect(statusAt(data, '12:05')).toEqual({ tone: 'available', label: 'Available now until 13:00' })
  })

  test('another day: the first time that can be booked', () => {
    const data = day(['00:00', '08:00', 'booked'], ['08:00', '24:00', 'free'])

    expect(statusAt(data, '07:00', false)).toEqual({ tone: 'available', label: 'Available from 08:00' })
  })

  test('nothing left to book: fully booked', () => {
    const data = day(['00:00', '12:00', 'free'], ['12:00', '24:00', 'booked'])

    expect(statusAt(data, '13:00', false)).toEqual({ tone: 'neutral', label: 'Fully booked' })
  })
})
