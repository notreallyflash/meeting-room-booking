import { useMutation, useQuery, useQueryClient, type Query, type QueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { announceSessionChange } from '../auth/sessionMarker'
import { ApiError, apiRequest, retryRead, retryReadDelay } from './client'
import type {
  CompleteRegistrationRequest,
  Employee,
  LoginRequest,
  Message,
  RegisterRequest,
  RegistrationStatus,
} from './types'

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
    // A server waking from sleep is retried for a while, a timeout once; other errors show at once.
    retry: retryRead,
    retryDelay: retryReadDelay,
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
        safeToRepeat: true, // signing in twice saves nothing twice
      }),
    // Other tabs are told twice (auth/sessionMarker.ts): before the request, because the
    // cookie changes the moment the server answers, even if this tab is then in the
    // background; and after it, for a tab that checked in between and saw the old session.
    onMutate: announceSessionChange,
    onSuccess: (employee) => {
      announceSessionChange()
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
    onMutate: announceSessionChange, // other tabs hide their pages until they have checked
    // Whatever the server answered, forget everything about this employee locally.
    onSettled: () => {
      queryClient.setQueryData(SESSION_KEY, null)
      clearEmployeeData(queryClient)
    },
  })
}

// --- Registration (public: a 401 here never means "your session ended") -------------

/**
 * Whether self-service registration is switched on; treated as off if it cannot
 * be read. Deliberately kept out of the query cache: after sign-out that cache
 * must hold nothing but the session (see queryClient.ts and its tests).
 */
export function useRegistrationStatus(): { isPending: boolean; enabled: boolean } {
  const [status, setStatus] = useState<RegistrationStatus | null>(null)
  useEffect(() => {
    let current = true
    apiRequest<RegistrationStatus>('/auth/registration', { skipUnauthorizedHandler: true })
      .catch((): RegistrationStatus => ({ enabled: false }))
      .then((answer) => {
        if (current) setStatus({ enabled: answer.enabled === true })
      })
    return () => {
      current = false
    }
  }, [])
  return { isPending: status === null, enabled: status?.enabled ?? false }
}

/** Ask for an account. The answer is the same whether or not the address already has one. */
export function useRegister() {
  return useMutation({
    mutationFn: (request: RegisterRequest) =>
      apiRequest<Message>('/auth/register', {
        method: 'POST',
        body: request,
        skipUnauthorizedHandler: true,
      }),
  })
}

/** Finish registering with the emailed link's token and a new password. Does not sign in. */
export function useCompleteRegistration() {
  return useMutation({
    mutationFn: (request: CompleteRegistrationRequest) =>
      apiRequest<Message>('/auth/register/complete', {
        method: 'POST',
        body: request,
        skipUnauthorizedHandler: true,
      }),
  })
}
