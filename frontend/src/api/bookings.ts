import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AVAILABILITY_KEY } from './availability'
import { apiRequest } from './client'
import type { Booking, BookingCreate, BookingScope } from './types'

export const BOOKINGS_KEY = 'bookings'

export function useMyBookings(scope: BookingScope) {
  return useQuery({
    queryKey: [BOOKINGS_KEY, 'mine', scope],
    queryFn: () => apiRequest<Booking[]>(`/bookings/mine?scope=${scope}`),
    retry: false,
  })
}

/** Full details of one of the employee's own bookings. */
export function useBooking(id: string, enabled: boolean) {
  return useQuery({
    queryKey: [BOOKINGS_KEY, 'detail', id],
    queryFn: () => apiRequest<Booking>(`/bookings/${id}`),
    enabled,
    retry: false,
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
  const refresh = useRefreshBookings()
  return useMutation({
    mutationFn: (booking: BookingCreate) =>
      apiRequest<Booking>('/bookings', { method: 'POST', body: booking }),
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
