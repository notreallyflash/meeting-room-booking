import { QueryClient } from '@tanstack/react-query'
import { SESSION_KEY, clearEmployeeData } from './api/auth'
import { setUnauthorizedHandler } from './api/client'
import type { Employee } from './api/types'
import { verifySessionOnReturn } from './auth/sessionCheck'
import { markSessionExpired } from './auth/sessionExpiry'
import { dropDraftUnlessFor } from './components/meeting/heldDraft'

/**
 * Creates the app's query client and connects it to the API layer.
 *
 * When any request is answered with 401, the session is cleared, which sends the
 * employee to the login screen, and everything cached for them is dropped. Other
 * errors (400, 403, 404, 409, 5xx, network) never do this. Repeated 401s are
 * harmless: once signed out there is nothing left to clear.
 *
 * Separately, whenever the signed-in employee changes for any reason (log out,
 * expiry, or another tab signing someone else in), cached data is dropped, so one
 * employee's data is never shown under another's session. Returning to the tab
 * re-checks the session before anything refreshes (auth/sessionCheck.ts).
 */
export function createAppQueryClient(): QueryClient {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { refetchOnWindowFocus: false },
    },
  })

  setUnauthorizedHandler(() => {
    const signedIn = queryClient.getQueryData<Employee | null>(SESSION_KEY)
    if (signedIn) {
      markSessionExpired()
      queryClient.setQueryData(SESSION_KEY, null)
    }
    clearEmployeeData(queryClient)
  })

  let currentEmployeeId: string | null | undefined // undefined: not known yet
  queryClient.getQueryCache().subscribe((event) => {
    if (event.type !== 'updated' || event.query.queryKey[0] !== SESSION_KEY[0]) return
    const session = event.query.state.data as Employee | null | undefined
    if (session === undefined) return // still loading
    const id = session?.id ?? null
    if (currentEmployeeId !== undefined && id !== currentEmployeeId) clearEmployeeData(queryClient)
    // Unsaved notes held across an expired session are for the same employee only.
    if (id) dropDraftUnlessFor(id)
    currentEmployeeId = id
  })

  verifySessionOnReturn(queryClient)
  return queryClient
}
