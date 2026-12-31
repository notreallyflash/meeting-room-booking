/** Request and response shapes, mirroring the backend's Pydantic models. */

/** backend/app/api/auth.py: EmployeeOut */
export type EmployeeRole = 'employee' | 'admin'

export interface Employee {
  id: string
  full_name: string
  email: string
  /**
   * 'admin': an Office Administrator. Only decides what the app shows; the server
   * checks the role itself on every admin request.
   */
  role: EmployeeRole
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

/**
 * backend/app/google_calendar.py: SyncStatus. Where the booking's Google Calendar
 * event stands: synced (matches the booking), pending (not yet; the server keeps
 * retrying by itself), failed (retrying stopped; the owner can try again) or
 * disabled (sync is off). The booking itself is saved in every case.
 */
export type CalendarSyncStatus = 'synced' | 'pending' | 'failed' | 'disabled'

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
  /** null when nothing is recorded (a booking from before sync state was kept). */
  calendar_sync?: CalendarSyncStatus | null
  /** True when an Office Administrator cancelled it on the booker's behalf. */
  cancelled_by_office?: boolean
  /** The reason the office gave, shown to the booker. */
  cancel_reason?: string | null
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

// --- Office Administrator (backend/app/api/admin.py) ---------------------------------

/** AdminRoomOut: every room, active or not, with its upcoming confirmed bookings. */
export interface AdminRoom extends Room {
  upcoming_bookings: number
}

/** RoomCreate / RoomUpdate. */
export interface RoomInput {
  name: string
  capacity: number
  description: string | null
  amenities: string[]
}

export interface AdminBooking {
  id: string
  title: string
  start_at: string
  end_at: string
  status: BookingStatus
  room_id: string
  room_name: string
  attendee_count: number | null
  employee_id: string
  employee_name: string
  employee_email: string
  created_at: string
  /** The administrator who cancelled it, or null. */
  cancelled_by_name: string | null
  cancel_reason: string | null
  calendar_sync: CalendarSyncStatus | null
}

export interface AdminBookingPage {
  bookings: AdminBooking[]
  total: number
}

export interface AdminBookingFilters {
  from?: string
  to?: string
  room_id?: string
  status?: BookingStatus
  search?: string
  /** Only bookings whose Google Calendar event is in this state (applied by the server, before paging). */
  calendar_sync?: CalendarSyncFilter
  limit?: number
  offset?: number
}

/** The calendar states GET /admin/bookings can filter by: the two that may need attention. */
export type CalendarSyncFilter = 'pending' | 'failed'

export interface RoomUtilisation {
  room_id: string
  room_name: string
  is_active: boolean
  capacity: number | null
  bookings: number
  booked_minutes: number
  open_minutes: number
  /** Booked share of open time, 0 to 1; null when the room had no open time. */
  utilisation: number | null
  average_attendees: number | null
}

export interface AuditEntry {
  id: string
  created_at: string
  /** null: the owner's operator tool (scripts/admin_role.py). */
  actor_name: string | null
  action: string
  target_type: 'room' | 'booking' | 'employee'
  target_id: string
  reason: string | null
  detail: Record<string, unknown>
}
