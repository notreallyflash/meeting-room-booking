import { useMutation, useQuery, useQueryClient, type Query, type QueryClient } from '@tanstack/react-query'
import { ApiError, apiRequest } from './client'
import type { Employee, LoginRequest } from './types'

export const SESSION_KEY = ['session'] as const

/** Everything cached except the session itself belongs to one signed-in employee. */
function isEmployeeData(query: Query): boolean {
  return query.queryKey[0] !== SESSION_KEY[0]
}

/**
 * Forgets everything cached for the current employee: bookings, booking details,
 * schedules. Requests still in flight are cancelled first, so a late answer for
 * the previous employee cannot land in the cache afterwards. Does nothing when
 * there is nothing cached, so calling it again is harmless.
 */
export function clearEmployeeData(queryClient: QueryClient): void {
  const filters = { predicate: isEmployeeData }
  if (queryClient.getQueryCache().findAll(filters).length === 0) return
  void queryClient.cancelQueries(filters)
  queryClient.removeQueries(filters)
}

/**
 * The signed-in employee, or null when nobody is signed in.
 * This is how a page refresh restores the session: the browser still holds the
 * cookie, so /auth/me answers with the employee. It is checked again whenever
 * the employee returns to the tab (auth/sessionCheck.ts), in case another tab
 * signed someone else in (the cookie is shared), or the session ended meanwhile.
 */
export function useSession() {
  return useQuery({
    queryKey: SESSION_KEY,
    queryFn: async (): Promise<Employee | null> => {
      try {
        return await apiRequest<Employee>('/auth/me', { skipUnauthorizedHandler: true })
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'unauthorized') return null
        throw error // network or server trouble: unknown, not "signed out"
      }
    },
    staleTime: Infinity,
    retry: false,
  })
}

export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (credentials: LoginRequest) =>
      apiRequest<Employee>('/auth/login', {
        method: 'POST',
        body: credentials,
        skipUnauthorizedHandler: true,
      }),
    onSuccess: (employee) => {
      // Clear first, so nothing from a previous employee is ever shown to this one.
      clearEmployeeData(queryClient)
      queryClient.setQueryData(SESSION_KEY, employee)
    },
  })
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      apiRequest<void>('/auth/logout', { method: 'POST', skipUnauthorizedHandler: true }),
    // Whatever the server answered, forget everything about this employee locally.
    onSettled: () => {
      queryClient.setQueryData(SESSION_KEY, null)
      clearEmployeeData(queryClient)
    },
  })
}
