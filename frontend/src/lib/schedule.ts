/** Pure calculations on the availability response. No React, no network. */

import type { Availability } from '../api/types'

const MINUTE = 60_000

export interface Range {
  start: number // epoch milliseconds
  end: number
}

/**
 * The parts of the day that can still be booked: the API's free intervals,
 * minus anything already in the past, snapped to the slot grid.
 * Empty on a non-working day or once the whole day is behind us.
 */
export function bookableRanges(availability: Availability, now: number): Range[] {
  if (!availability.window) return []
  const slot = availability.slot_minutes * MINUTE
  const gridStart = Date.parse(availability.window.start_at)
  const snapUp = (at: number) => gridStart + Math.ceil((at - gridStart) / slot) * slot
  const snapDown = (at: number) => gridStart + Math.floor((at - gridStart) / slot) * slot

  const ranges: Range[] = []
  for (const interval of availability.intervals) {
    if (interval.status !== 'free') continue
    const start = snapUp(Math.max(Date.parse(interval.start_at), now))
    const end = snapDown(Date.parse(interval.end_at))
    if (end - start >= slot) ranges.push({ start, end })
  }
  return ranges
}

/** Every slot a booking may start on. */
export function startOptions(ranges: Range[], slotMinutes: number): number[] {
  const slot = slotMinutes * MINUTE
  const starts: number[] = []
  for (const range of ranges) {
    for (let at = range.start; at + slot <= range.end; at += slot) starts.push(at)
  }
  return starts
}

/**
 * Every time a booking starting at `start` may end: slot steps up to the end
 * of the free stretch it sits in, so the result can never overlap a booking.
 */
export function endOptions(ranges: Range[], start: number, slotMinutes: number): number[] {
  const slot = slotMinutes * MINUTE
  const range = ranges.find((candidate) => start >= candidate.start && start < candidate.end)
  if (!range) return []
  const ends: number[] = []
  for (let at = start + slot; at <= range.end; at += slot) ends.push(at)
  return ends
}

/** The end to preselect: one hour if the room is free that long, otherwise the longest shorter option. */
export function defaultEnd(ends: number[], start: number): number | null {
  if (ends.length === 0) return null
  const oneHour = start + 60 * MINUTE
  const fitting = ends.filter((end) => end <= oneHour)
  return fitting.length > 0 ? fitting[fitting.length - 1] : ends[0]
}
