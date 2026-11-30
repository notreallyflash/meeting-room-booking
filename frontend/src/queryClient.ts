import { QueryClient } from '@tanstack/react-query'
import { SESSION_KEY } from './api/auth'
import { setUnauthorizedHandler } from './api/client'
import { markSessionExpired } from './auth/sessionExpiry'

/**
 * Creates the app's query client and connects it to the API layer: when any
 * request is answered with 401, the session is cleared, which sends the
 * employee to the login screen. Network errors never do this.
 */
export function createAppQueryClient(): QueryClient {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { refetchOnWindowFocus: false },
    },
  })

  setUnauthorizedHandler(() => {
    if (queryClient.getQueryData(SESSION_KEY)) markSessionExpired()
    queryClient.setQueryData(SESSION_KEY, null)
  })

  return queryClient
}
