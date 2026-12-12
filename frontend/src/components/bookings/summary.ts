import type { Booking, BookingStatus, Employee, ScheduledBooking } from '../../api/types'

/**
 * What the details dialog needs to open. It can come from the schedule (any
 * employee's booking, public fields only) or from My Bookings (own booking,
 * all fields).
 */
export interface BookingSummary {
  id: string
  title: string
  start_at: string
  end_at: string
  booked_by: string
  is_mine: boolean
  status?: BookingStatus
  description?: string | null
  /** The room's id. A schedule lists one room's bookings, so it knows the room. */
  room_id?: string
  /** Only the owner sees it (GET /bookings/{id}); null when unknown. */
  attendee_count?: number | null
}

export function fromSchedule(booking: ScheduledBooking, roomId: string): BookingSummary {
  // The schedule only lists confirmed bookings.
  return { ...booking, status: 'confirmed', room_id: roomId }
}

export function fromOwnBooking(booking: Booking, owner: Employee): BookingSummary {
  return {
    id: booking.id,
    title: booking.title,
    start_at: booking.start_at,
    end_at: booking.end_at,
    booked_by: owner.full_name,
    is_mine: true,
    status: booking.status,
    description: booking.description,
    room_id: booking.room_id,
    attendee_count: booking.attendee_count,
  }
}

/** Mirrors the backend rule: only a confirmed booking that has not ended can be cancelled. */
export function canCancel(status: BookingStatus | undefined, endAt: string, now: number): boolean {
  return status === 'confirmed' && Date.parse(endAt) > now
}
