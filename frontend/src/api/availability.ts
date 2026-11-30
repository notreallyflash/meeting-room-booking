import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { apiRequest } from './client'
import type { Availability } from './types'

export const AVAILABILITY_KEY = 'availability'

/** One day's schedule. `day` is YYYY-MM-DD in the office time zone. */
export function useAvailability(day: string, options: { keepPrevious?: boolean } = {}) {
  return useQuery({
    queryKey: [AVAILABILITY_KEY, day],
    queryFn: () => apiRequest<Availability>(`/availability?date=${encodeURIComponent(day)}`),
    placeholderData: options.keepPrevious ? keepPreviousData : undefined,
    // Other people book too: refresh when the employee comes back to the tab.
    refetchOnWindowFocus: true,
    staleTime: 15_000,
    retry: false,
  })
}
