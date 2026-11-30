import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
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
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <App />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { user, queryClient, ...view }
}
