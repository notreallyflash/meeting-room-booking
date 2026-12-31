import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AVAILABILITY_KEY } from './availability'
import { apiRequest, retryRead, retryReadDelay } from './client'
import { BOOKINGS_KEY } from './bookings'
import { ROOMS_KEY } from './rooms'
import type {
  AdminBooking,
  AdminBookingFilters,
  AdminBookingPage,
  AdminRoom,
  AuditEntry,
  CalendarSyncStatus,
  RoomInput,
  RoomUtilisation,
} from './types'

/**
 * Office Administrator screens (/api/v1/admin). The server refuses every one of
 * these to anyone who is not an administrator (403); the app only shows them to
 * administrators for convenience. Like everything else cached, they are forgotten
 * on sign-out (api/auth.ts: clearEmployeeData).
 */
export const ADMIN_KEY = 'admin'

const QUERY_DEFAULTS = { retry: retryRead, retryDelay: retryReadDelay }

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') search.set(name, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export function useAdminRooms() {
  return useQuery({
    queryKey: [ADMIN_KEY, 'rooms'],
    queryFn: () => apiRequest<AdminRoom[]>('/admin/rooms'),
    ...QUERY_DEFAULTS,
  })
}

export function useAdminBookings(filters: AdminBookingFilters) {
  return useQuery({
    queryKey: [ADMIN_KEY, 'bookings', filters],
    queryFn: () => apiRequest<AdminBookingPage>(`/admin/bookings${query({ ...filters })}`),
    placeholderData: (previous) => previous,
    ...QUERY_DEFAULTS,
  })
}

/**
 * Whether Google Calendar sync is switched on, from the server's health check: its
 * calendar_sync is "off" exactly when sync is not configured (backend/app/api/health.py).
 * While that is not known (still loading, or the check failed) the answer is false, so
 * the page offers nothing that depends on sync rather than guess.
 */
export function useCalendarSyncEnabled(): boolean {
  const health = useQuery({
    queryKey: [ADMIN_KEY, 'calendar-sync-enabled'],
    queryFn: () => apiRequest<{ calendar_sync: 'off' | 'ok' | 'degraded' }>('/health'),
    staleTime: 5 * 60_000,
    ...QUERY_DEFAULTS,
  })
  return health.data !== undefined && health.data.calendar_sync !== 'off'
}

/** Asks nothing until both dates are set: the server refuses a range missing either (422). */
export function useUtilisation(from: string, to: string) {
  return useQuery({
    queryKey: [ADMIN_KEY, 'utilisation', from, to],
    queryFn: () => apiRequest<RoomUtilisation[]>(`/admin/utilisation${query({ from, to })}`),
    enabled: Boolean(from && to),
    ...QUERY_DEFAULTS,
  })
}

export function useAuditTrail(limit = 50) {
  return useQuery({
    queryKey: [ADMIN_KEY, 'audit', limit],
    queryFn: () => apiRequest<AuditEntry[]>(`/admin/audit${query({ limit })}`),
    ...QUERY_DEFAULTS,
  })
}

/** After any change: the admin lists, the room list, schedules and bookings. */
function useRefreshAfterChange() {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: [ADMIN_KEY] })
    void queryClient.invalidateQueries({ queryKey: ROOMS_KEY })
    void queryClient.invalidateQueries({ queryKey: [BOOKINGS_KEY] })
    void queryClient.invalidateQueries({ queryKey: [AVAILABILITY_KEY] })
  }
}

export function useSaveRoom() {
  const refresh = useRefreshAfterChange()
  return useMutation({
    mutationFn: ({ id, room }: { id: string | null; room: Partial<RoomInput> }) =>
      id === null
        ? apiRequest<AdminRoom>('/admin/rooms', { method: 'POST', body: room })
        : apiRequest<AdminRoom>(`/admin/rooms/${id}`, { method: 'PATCH', body: room }),
    onSuccess: refresh,
  })
}

export function useSetRoomActive() {
  const refresh = useRefreshAfterChange()
  return useMutation({
    mutationFn: ({ id, active, reason }: { id: string; active: boolean; reason: string }) =>
      apiRequest<AdminRoom>(`/admin/rooms/${id}/${active ? 'activate' : 'deactivate'}`, {
        method: 'POST',
        body: { reason: reason.trim() || null },
      }),
    onSuccess: refresh,
  })
}

export function useCancelOnBehalf() {
  const refresh = useRefreshAfterChange()
  return useMutation({
    mutationFn: ({ booking, reason }: { booking: AdminBooking; reason: string }) =>
      apiRequest<{ id: string; status: 'cancelled'; cancel_reason: string; calendar_sync: CalendarSyncStatus }>(
        `/admin/bookings/${booking.id}/cancel`,
        { method: 'POST', body: { reason } },
      ),
    onSuccess: refresh,
  })
}
