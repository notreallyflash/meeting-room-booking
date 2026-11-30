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
}

export function fromSchedule(booking: ScheduledBooking): BookingSummary {
  return { ...booking, status: 'confirmed' } // the schedule only lists confirmed bookings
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
  }
}

/** Mirrors the backend rule: only a confirmed booking that has not ended can be cancelled. */
export function canCancel(status: BookingStatus | undefined, endAt: string, now: number): boolean {
  return status === 'confirmed' && Date.parse(endAt) > now
}
