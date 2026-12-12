/** What the room is doing now, in words (the Atrium design's wording), from the day's API intervals and bookable ranges. */

import type { Availability } from '../api/types'
import type { Range } from './schedule'
import { formatEndTime, formatTime } from './time'

export type RoomStatusTone = 'available' | 'busy' | 'neutral'

export interface RoomStatus {
  tone: RoomStatusTone
  label: string
}

/**
 * The end of the booked stretch that contains `now`: the current booking plus any
 * bookings that follow it back to back (the API gives one interval per booking).
 */
function endOfBookedStretch(data: Availability, now: number): number | null {
  const intervals = data.intervals.map((interval) => ({
    start: Date.parse(interval.start_at),
    end: Date.parse(interval.end_at),
    booked: interval.status === 'booked',
  }))
  let index = intervals.findIndex((interval) => interval.start <= now && now < interval.end)
  if (index === -1 || !intervals[index].booked) return null
  let end = intervals[index].end
  while (intervals[index + 1]?.booked && intervals[index + 1].start === end) {
    index += 1
    end = intervals[index].end
  }
  return end
}

/**
 * The room's status for a day that can be booked. `ranges` must be bookableRanges(data, now):
 * the same bookable times the Available times list and the booking form offer.
 */
export function roomStatus(data: Availability, ranges: Range[], now: number, isToday: boolean): RoomStatus {
  if (isToday) {
    const bookedUntil = endOfBookedStretch(data, now)
    if (bookedUntil !== null) {
      // Until it can actually be booked again: the first bookable time after the booked
      // stretch (the same as its end, unless what follows is too short to book).
      const next = ranges.find((range) => range.start >= bookedUntil)
      return { tone: 'busy', label: `Booked until ${formatEndTime(next?.start ?? bookedUntil)}` }
    }
    const current = data.intervals.find(
      (interval) => Date.parse(interval.start_at) <= now && now < Date.parse(interval.end_at),
    )
    const availableNow = ranges.find((range) => range.start <= now + 30 * 60_000 && now < range.end)
    if (current?.status === 'free' && availableNow) {
      return { tone: 'available', label: `Free until ${formatEndTime(availableNow.end)}` }
    }
  }
  if (ranges.length === 0) {
    // Today, once no slot of the window can still start (office hours over, or the last
    // slot of the day already begun), the room is closed, not booked: "Fully booked" is
    // only for a day whose remaining bookable time is taken.
    if (isToday && data.window && now > Date.parse(data.window.end_at) - data.slot_minutes * 60_000) {
      return { tone: 'neutral', label: 'Closed for today' }
    }
    return { tone: 'neutral', label: 'Fully booked' }
  }
  return { tone: 'available', label: `Free from ${formatTime(ranges[0].start)}` }
}
