import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AVAILABILITY_KEY } from './availability'
import { ApiError, apiRequest, retryRead, retryReadDelay } from './client'
import { ROOMS_KEY } from './rooms'
import type { Booking, BookingCreate, BookingScope } from './types'

export const BOOKINGS_KEY = 'bookings'

export function useMyBookings(scope: BookingScope) {
  return useQuery({
    queryKey: [BOOKINGS_KEY, 'mine', scope],
    queryFn: () => apiRequest<Booking[]>(`/bookings/mine?scope=${scope}`),
    // A server waking from sleep is retried for a while, a timeout once; other errors show at once.
    retry: retryRead,
    retryDelay: retryReadDelay,
    // The server retries by itself; keep "Google Calendar updating" markers current.
    refetchInterval: (query) => pendingRefreshInterval(query.state.data),
  })
}

/** How often bookings whose calendar update is still pending are checked again. */
export const CALENDAR_PENDING_REFRESH_MS = 10_000

/** A refetchInterval: check again while any of these bookings is pending, else never. */
export function pendingRefreshInterval(data: Booking | Booking[] | undefined): number | false {
  const bookings = data === undefined ? [] : Array.isArray(data) ? data : [data]
  return bookings.some((booking) => booking.calendar_sync === 'pending') ? CALENDAR_PENDING_REFRESH_MS : false
}

/** Full details of one of the employee's own bookings. */
export function useBooking(id: string, enabled: boolean) {
  return useQuery({
    queryKey: [BOOKINGS_KEY, 'detail', id],
    queryFn: () => apiRequest<Booking>(`/bookings/${id}`),
    enabled,
    // A server waking from sleep is retried for a while, a timeout once; other errors show at once.
    retry: retryRead,
    retryDelay: retryReadDelay,
    // The server retries by itself; keep the open dialog's status current meanwhile.
    refetchInterval: (query) => pendingRefreshInterval(query.state.data),
  })
}

/** After any change, the schedule and every booking list are out of date. */
function useRefreshBookings() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: [AVAILABILITY_KEY] }),
      queryClient.invalidateQueries({ queryKey: [BOOKINGS_KEY] }),
    ])
}

export function useCreateBooking() {
  const queryClient = useQueryClient()
  const refresh = useRefreshBookings()
  return useMutation({
    mutationFn: (booking: BookingCreate) =>
      apiRequest<Booking>('/bookings', { method: 'POST', body: booking }),
    // A refused room (deactivated or removed: 409 or 422) may mean the room list is out of date.
    onError: (error) => {
      if (error instanceof ApiError && (error.status === 409 || error.status === 422)) {
        void queryClient.invalidateQueries({ queryKey: ROOMS_KEY })
      }
    },
    // Also on failure: a conflict means someone else's booking is not on screen yet.
    onSettled: refresh,
  })
}

export function useCancelBooking() {
  const refresh = useRefreshBookings()
  return useMutation({
    mutationFn: (id: string) => apiRequest<Booking>(`/bookings/${id}`, { method: 'DELETE' }),
    onSettled: refresh,
  })
}

/** Try the booking's Google Calendar update again now (the owner's own bookings only). */
export function useRetryCalendarSync() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      apiRequest<Booking>(`/bookings/${id}/calendar-sync`, { method: 'POST' }),
    onSuccess: (booking) => {
      queryClient.setQueryData([BOOKINGS_KEY, 'detail', booking.id], booking)
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: [BOOKINGS_KEY] }),
  })
}
