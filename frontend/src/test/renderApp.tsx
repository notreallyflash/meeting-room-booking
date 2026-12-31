import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RouterProvider, createMemoryRouter, useLocation } from 'react-router'
import { vi } from 'vitest'
import { App } from '../App'
import { clearSessionExpired } from '../auth/sessionExpiry'
import { createAppQueryClient } from '../queryClient'
import { NOW } from './fakeApi'

function LocationProbe() {
  const location = useLocation()
  return <span data-testid="location">{location.pathname + location.search}</span>
}

/**
 * Renders the whole app at a route, wired exactly as in main.tsx.
 * Only the clock is faked (fixed at NOW); timers and promises run normally.
 */
export function renderApp(route = '/') {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(NOW))
  clearSessionExpired()

  const queryClient = createAppQueryClient()
  const user = userEvent.setup()
  // A data router, as in main.tsx: the meeting workspace holds navigation through it.
  const router = createMemoryRouter(
    [
      {
        path: '*',
        element: (
          <>
            <App />
            <LocationProbe />
          </>
        ),
      },
    ],
    { initialEntries: [route] },
  )
  const view = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { user, queryClient, router, ...view }
}
