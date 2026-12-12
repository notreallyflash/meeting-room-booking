import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { apiRequest, retryWhileStarting, STARTUP_RETRY_DELAY_MS } from './client'
import type { Availability } from './types'

export const AVAILABILITY_KEY = 'availability'

/** The request for one room's day: shared by every view, so they share one cache entry. */
function availabilityQuery(day: string, roomId: string | undefined) {
  return {
    queryKey: [AVAILABILITY_KEY, roomId, day],
    queryFn: () =>
      apiRequest<Availability>(
        `/availability?date=${encodeURIComponent(day)}&room_id=${encodeURIComponent(roomId!)}`,
      ),
    enabled: roomId !== undefined,
    // Other people book too: refresh when the employee comes back to the tab.
    refetchOnWindowFocus: true,
    staleTime: 15_000,
    // A server waking from sleep is retried for a while; every other error is shown at once.
    retry: retryWhileStarting,
    retryDelay: STARTUP_RETRY_DELAY_MS,
  }
}

/**
 * One room's schedule for one day. `day` is YYYY-MM-DD in the office time zone.
 *
 * The room is part of the cache key, so one room's bookings can never be shown
 * as another's. Nothing is requested until a room is known (`roomId` undefined).
 */
export function useAvailability(
  day: string,
  roomId: string | undefined,
  options: { keepPrevious?: boolean } = {},
) {
  return useQuery({
    ...availabilityQuery(day, roomId),
    placeholderData: options.keepPrevious ? keepPreviousData : undefined,
  })
}

/**
 * Several room-days at once, from the same endpoint (GET /availability, one room and
 * one day per request): every room for a day (Day view), or one room for each day of
 * a week (Week view). Each keeps its own cache entry, under the same key as above.
 */
export function useAvailabilities(requests: { day: string; roomId: string }[]) {
  return useQueries({ queries: requests.map(({ day, roomId }) => availabilityQuery(day, roomId)) })
}
