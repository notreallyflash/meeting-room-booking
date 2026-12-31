/**
 * Slow and unanswered requests (U4): a read that times out is asked once more and never
 * warns about a change; a change that times out is never sent again and says its outcome
 * is unknown; the waiting notice promises no more than the app actually waits.
 */
import { screen, waitFor, within } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import {
  ApiError,
  apiRequest,
  READ_TIMEOUT_MESSAGE,
  REQUEST_TIMEOUT_MS,
  retryRead,
  retryReadDelay,
  STARTING_MESSAGE,
  STARTUP_RETRY_DELAY_MS,
  TIMEOUT_RETRIES,
  WRITE_TIMEOUT_MESSAGE,
} from '../api/client'
import { SLOW_NOTICE } from '../lib/useSlowNotice'
import { createFakeApi, LAYLA, PASSWORD } from './fakeApi'
import { renderApp } from './renderApp'

function timedOut(message = READ_TIMEOUT_MESSAGE) {
  return new ApiError(0, 'network', message, null, true)
}

function timingOut() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => {
      throw new DOMException('The operation timed out.', 'TimeoutError')
    }),
  )
}

// --- What a timeout says ---------------------------------------------------------------

test('a read that times out says nothing about a change', async () => {
  timingOut()
  const failure = (await apiRequest('/availability?date=2026-12-06').catch((error: unknown) => error)) as ApiError

  expect(failure).toBeInstanceOf(ApiError)
  expect(failure.timedOut).toBe(true)
  expect(failure.message).toBe(READ_TIMEOUT_MESSAGE)
  expect(failure.message).not.toMatch(/saved/)
})

test.each(['POST', 'PATCH', 'DELETE'] as const)('a %s that times out says the change may have been saved', async (method) => {
  timingOut()
  const failure = (await apiRequest('/bookings/1', { method }).catch((error: unknown) => error)) as ApiError

  expect(failure.timedOut).toBe(true)
  expect(failure.message).toBe(WRITE_TIMEOUT_MESSAGE)
})

test('an unreachable server is not reported as a timeout', async () => {
  createFakeApi().fail('GET', '/rooms', 'network')
  const failure = (await apiRequest('/rooms').catch((error: unknown) => error)) as ApiError

  expect(failure.timedOut).toBe(false)
  expect(failure.message).toMatch(/Could not reach the server/)
})

// --- What is retried ---------------------------------------------------------------------

test('a timed-out read is retried once, at once, and never a second time', () => {
  expect(TIMEOUT_RETRIES).toBe(1)
  expect(retryRead(0, timedOut())).toBe(true)
  expect(retryRead(1, timedOut())).toBe(false)
  // Nor after the retries for a starting server: the chain always ends.
  expect(retryRead(2, timedOut())).toBe(false)
  expect(retryReadDelay(0, timedOut())).toBe(0)
  expect(retryReadDelay(0, new ApiError(502, 'network', STARTING_MESSAGE))).toBe(STARTUP_RETRY_DELAY_MS)
})

test('the waiting notice promises what a read really waits: the first attempt and one retry', () => {
  expect(SLOW_NOTICE).toMatch(/up to a minute/)
  expect((REQUEST_TIMEOUT_MS * (1 + TIMEOUT_RETRIES)) / 1000).toBe(60)
})

test('a schedule whose first load times out is loaded again by itself, with no error shown', async () => {
  const api = createFakeApi()
  api.fail('GET', '/availability', 'timeout')
  renderApp('/')

  expect(await screen.findByRole('region', { name: 'Room calendar' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(api.callsTo('GET', '/availability').length).toBeGreaterThanOrEqual(2)
})

test('a schedule that keeps timing out stops after one retry, and its message is about loading', async () => {
  const api = createFakeApi()
  api.fail('GET', '/rooms', 'timeout', 'always')
  renderApp('/')

  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent(READ_TIMEOUT_MESSAGE)
  expect(alert).not.toHaveTextContent(/saved/)
  expect(within(alert).getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  expect(api.callsTo('GET', '/rooms')).toHaveLength(2)
})

test('a booking that times out is sent once, and says it may have been saved', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeEnabled())
  api.fail('POST', '/bookings', 'timeout', 'always')

  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent(WRITE_TIMEOUT_MESSAGE)
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1) // never repeated by itself
})

test('signing in that times out asks to try again, without mentioning a change', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await user.type(await screen.findByLabelText('Work email'), LAYLA.email)
  await user.type(screen.getByLabelText('Password'), PASSWORD)
  api.fail('POST', '/auth/login', 'timeout', 'always')

  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(READ_TIMEOUT_MESSAGE)
  expect(api.callsTo('POST', '/auth/login')).toHaveLength(1)
})
