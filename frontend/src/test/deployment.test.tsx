/**
 * Behaviour that matters once the app is hosted on a service that sleeps when idle
 * (Render Free), plus red-team checks of stale state and untrusted text.
 */
import { act, renderHook, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, apiRequest, retryWhileStarting, STARTING_MESSAGE, STARTUP_RETRIES } from '../api/client'
import { SLOW_NOTICE, SLOW_NOTICE_MS, useSlowNotice } from '../lib/useSlowNotice'
import { at, createFakeApi, TODAY } from './fakeApi'
import { renderApp } from './renderApp'

afterEach(() => {
  vi.useRealTimers()
})

// --- A server waking up ----------------------------------------------------------------

test('a slow first load explains that the server is waking up, without an error', async () => {
  const api = createFakeApi()
  const release = api.hold('GET', '/auth/me')
  renderApp('/')

  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(screen.queryByText(SLOW_NOTICE)).not.toBeInTheDocument()
  expect(await screen.findByText(SLOW_NOTICE, {}, { timeout: SLOW_NOTICE_MS + 2_000 })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()

  release()
  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
  expect(screen.queryByText(SLOW_NOTICE)).not.toBeInTheDocument()
}, 15_000)

test('a gateway error while the server starts is retried automatically, with no error shown', async () => {
  const api = createFakeApi()
  api.fail('GET', '/auth/me', { status: 502 })
  renderApp('/')

  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(
    await screen.findByRole('heading', { name: /Sunday 6 December 2026/ }, { timeout: 6_000 }),
  ).toBeInTheDocument()
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(2)
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument() // never sent to login
}, 15_000)

test('the schedule also waits out a server that is starting', async () => {
  const api = createFakeApi()
  api.fail('GET', '/availability', { status: 503 })
  renderApp('/')

  expect(
    await screen.findByRole('region', { name: 'Room calendar' }, { timeout: 6_000 }),
  ).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(api.callsTo('GET', '/availability').length).toBeGreaterThanOrEqual(2)
}, 15_000)

test('a server that stays unavailable ends in a clear message with a retry', async () => {
  expect(retryWhileStarting(STARTUP_RETRIES - 1, new ApiError(502, 'network', STARTING_MESSAGE))).toBe(true)
  expect(retryWhileStarting(STARTUP_RETRIES, new ApiError(502, 'network', STARTING_MESSAGE))).toBe(false)
})

test('only "still starting" answers are retried: offline and real API errors show at once', () => {
  expect(retryWhileStarting(0, new ApiError(0, 'network', 'offline'))).toBe(false)
  for (const [status, kind] of [
    [401, 'unauthorized'],
    [404, 'not_found'],
    [409, 'conflict'],
    [422, 'invalid'],
    [500, 'server'],
  ] as const) {
    expect(retryWhileStarting(0, new ApiError(status, kind, 'x'))).toBe(false)
  }
  expect(retryWhileStarting(0, new Error('other'))).toBe(false)
})

test('a non-JSON success (for example a holding page) is never taken for data', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('<html>Service waking up</html>', { status: 200, headers: { 'Content-Type': 'text/html' } })),
  )
  const failure = apiRequest('/auth/me').catch((error: unknown) => error)

  const error = await failure
  expect(error).toBeInstanceOf(ApiError)
  expect((error as ApiError).kind).toBe('network')
  expect((error as ApiError).message).toBe(STARTING_MESSAGE)
})

test('a 204 with no body is still a success', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })))
  await expect(apiRequest('/auth/logout', { method: 'POST' })).resolves.toBeUndefined()
})

test('the slow notice appears only after the delay and clears when loading ends', () => {
  vi.useFakeTimers()
  const { result, rerender } = renderHook(({ active }) => useSlowNotice(active), {
    initialProps: { active: true },
  })
  expect(result.current).toBe(false)
  act(() => vi.advanceTimersByTime(SLOW_NOTICE_MS - 1))
  expect(result.current).toBe(false)
  act(() => vi.advanceTimersByTime(1))
  expect(result.current).toBe(true)
  rerender({ active: false })
  expect(result.current).toBe(false)
})

// --- Stale state ---------------------------------------------------------------------------

test('cancelling on My Bookings frees the slot on the schedule without a reload', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/')
  expect(await screen.findByRole('button', { name: /Team sync/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Book HQ Meeting Room from 13:00, Sunday 6 December 2026' })).not.toBeInTheDocument()

  await user.click(screen.getAllByRole('link', { name: 'My Bookings' })[0])
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))
  await waitFor(() => expect(api.state.bookings[0].status).toBe('cancelled'))

  await user.click(screen.getAllByRole('link', { name: 'Room Schedule' })[0])

  expect(await screen.findByRole('button', { name: 'Book HQ Meeting Room from 13:00, Sunday 6 December 2026' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument()
})

// --- Untrusted text ----------------------------------------------------------------------------

test('HTML and script in titles and descriptions are shown as text, never run', async () => {
  const api = createFakeApi()
  const title = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>'
  const description = '<a href="javascript:alert(1)">click</a>'
  api.addBooking({ title, description, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user, container } = renderApp('/')

  const card = await screen.findByRole('button', { name: new RegExp('img src=x') })
  expect(card).toHaveTextContent(title)
  await user.click(card)
  const dialog = await screen.findByRole('dialog')
  expect(dialog).toHaveTextContent(description)

  for (const root of [container, document.body]) {
    expect(root.querySelector('img[src="x"]')).toBeNull()
    expect(root.querySelector('script')).toBeNull()
    expect(root.querySelector('a[href^="javascript:"]')).toBeNull()
  }
  expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined()
})

test('a very long unbroken title is shown in full and can wrap', async () => {
  const api = createFakeApi()
  const title = 'A'.repeat(200)
  api.addBooking({ title, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  renderApp('/')

  const card = await screen.findByRole('button', { name: new RegExp(title) })
  expect(card).toHaveTextContent(title)
  // Some element around the title must allow breaking inside words, or it overflows.
  const wraps = [...card.querySelectorAll('*'), card].some((el) =>
    /break-words|break-all|wrap-anywhere|truncate|line-clamp/.test(el.className.toString()),
  )
  expect(wraps).toBe(true)
})
