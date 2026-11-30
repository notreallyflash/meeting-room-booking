import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiRequest } from './client'
import type { Employee, LoginRequest } from './types'

export const SESSION_KEY = ['session'] as const

/**
 * The signed-in employee, or null when nobody is signed in.
 * This is how a page refresh restores the session: the browser still holds the
 * cookie, so /auth/me answers with the employee.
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
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION_KEY[0] })
    },
  })
}
