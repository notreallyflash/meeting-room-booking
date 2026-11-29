import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, test, vi } from 'vitest'
import { App } from './App'

function renderApp() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

test('shows API and database as connected when the health check succeeds', async () => {
  const fetchMock = vi.fn(async () => Response.json({ status: 'ok', database: 'ok' }))
  vi.stubGlobal('fetch', fetchMock)

  renderApp()

  expect(screen.getByRole('heading', { name: 'Meeting Room Booking' })).toBeInTheDocument()
  expect(await screen.findAllByText('Connected')).toHaveLength(2)
  expect(fetchMock).toHaveBeenCalledWith('/api/v1/health', expect.anything())
})

test('shows the API as not reachable when the health check fails', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('', { status: 502 })),
  )

  renderApp()

  expect(await screen.findAllByText('Not reachable')).toHaveLength(2)
})
