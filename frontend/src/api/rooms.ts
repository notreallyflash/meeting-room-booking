import { useQuery } from '@tanstack/react-query'
import { apiRequest, retryWhileStarting, STARTUP_RETRY_DELAY_MS } from './client'
import type { Room } from './types'

export const ROOMS_KEY = ['rooms'] as const

/**
 * The rooms that can be booked (GET /rooms: active rooms, ordered by name).
 * Rooms change rarely, so the list is shared by every page and kept for a while.
 * It is cleared with the rest of the employee's data on sign-out (api/auth.ts).
 */
export function useRooms() {
  return useQuery({
    queryKey: ROOMS_KEY,
    queryFn: () => apiRequest<Room[]>('/rooms'),
    staleTime: 5 * 60_000,
    // A server waking from sleep is retried for a while; every other error is shown at once.
    retry: retryWhileStarting,
    retryDelay: STARTUP_RETRY_DELAY_MS,
  })
}
