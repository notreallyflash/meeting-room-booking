/** Request and response shapes, mirroring the backend's Pydantic models. */

/** backend/app/api/auth.py: EmployeeOut */
export interface Employee {
  id: string
  full_name: string
  email: string
}

/** backend/app/api/auth.py: LoginRequest */
export interface LoginRequest {
  email: string
  password: string
}

/** backend/app/api/registration.py: RegistrationStatus */
export interface RegistrationStatus {
  enabled: boolean
}

/** backend/app/api/registration.py: RegisterRequest. No password: that is chosen after verification. */
export interface RegisterRequest {
  full_name: string
  email: string
}

/** backend/app/api/registration.py: CompleteRequest */
export interface CompleteRegistrationRequest {
  token: string
  password: string
}

/** A plain confirmation, e.g. from the registration endpoints. */
export interface Message {
  detail: string
}

export type BookingStatus = 'confirmed' | 'cancelled'

/** backend/app/api/bookings.py: BookingOut. Only ever returned to the booking's owner. */
export interface Booking {
  id: string
  title: string
  description: string | null
  start_at: string
  end_at: string
  status: BookingStatus
  created_at: string
  updated_at: string
  room_id: string
  /** null when unknown, as for every booking made without one. */
  attendee_count: number | null
}

/**
 * backend/app/api/bookings.py: BookingCreate. The server sets the employee.
 * attendee_count is checked against the room's capacity, so it must never be
 * sent for a room whose capacity is unknown (null): the server refuses it.
 */
export interface BookingCreate {
  title: string
  description?: string | null
  start_at: string
  end_at: string
  room_id: string
  attendee_count?: number
}

/**
 * backend/app/rooms.py: RoomRead. GET /rooms lists active rooms only, by name.
 * capacity is null while it is unknown (the HQ room, until an admin sets it).
 */
export interface Room {
  id: string
  name: string
  capacity: number | null
  description: string | null
  /** Typed as string: a code added to the server later must not break the page. */
  amenities: string[]
  is_active: boolean
}

export type BookingScope = 'upcoming' | 'past'

/** backend/app/api/availability.py: ScheduledBooking. What everyone may see. */
export interface ScheduledBooking {
  id: string
  title: string
  start_at: string
  end_at: string
  booked_by: string
  is_mine: boolean
}

/** backend/app/api/availability.py: IntervalOut */
export interface Interval {
  start_at: string
  end_at: string
  status: 'free' | 'booked'
  booking_id: string | null
}

/** backend/app/api/availability.py: Availability */
export interface Availability {
  date: string
  timezone: string
  room_name: string
  slot_minutes: number
  is_working_day: boolean
  window: { start_at: string; end_at: string } | null
  bookings: ScheduledBooking[]
  intervals: Interval[]
}
