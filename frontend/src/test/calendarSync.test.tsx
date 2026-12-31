import { act, screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { CALENDAR_PENDING_REFRESH_MS, pendingRefreshInterval } from '../api/bookings'
import { ApiError, apiRequest, REQUEST_TIMEOUT_MS, WRITE_TIMEOUT_MESSAGE } from '../api/client'
import type { Booking, CalendarSyncStatus } from '../api/types'
import { calendarSyncLabel, calendarSyncNote, calendarSyncTone } from '../lib/calendarSync'
import { at, createFakeApi, TODAY } from './fakeApi'
import { renderApp } from './renderApp'

/**
 * Google Calendar sync state (design G1.5) as the employee sees it: a note on the
 * confirmation when the calendar has not caught up, the state and a retry in the
 * booking's details, and a marker in My Bookings. Nothing at all while sync is off.
 */

async function bookFromSchedule(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeEnabled())
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '12:00 (1 h)')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
}

test.each([
  ['synced', 'Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00.'],
  ['disabled', 'Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00.'],
  [
    'pending',
    'Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00. Google Calendar is still being updated and will catch up automatically.',
  ],
  [
    'failed',
    'Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00. Google Calendar could not be updated: the booking is saved, but it is not in your calendar yet. Open the booking to try again.',
  ],
] as const)('a new booking whose calendar is %s says so, and only when it matters', async (state, expected) => {
  const api = createFakeApi()
  api.state.calendarSync = state
  const { user } = renderApp('/')

  await bookFromSchedule(user)

  const notice = await screen.findByRole('status')
  await waitFor(() => expect(notice.textContent?.trim().startsWith(expected)).toBe(true))
  expect(notice.textContent).not.toMatch(/Google Calendar.*Google Calendar/)
  if (state === 'synced' || state === 'disabled') expect(notice).not.toHaveTextContent('Google Calendar')
  // A failure is never shown as a success: it is a warning, not the green confirmation.
  expect(notice).toHaveAttribute('data-tone', state === 'failed' ? 'warning' : 'success')
})

test('a calendar failure stays on screen until it is dismissed', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const api = createFakeApi()
    api.state.calendarSync = 'failed'
    const { user } = renderApp('/')
    await bookFromSchedule(user)
    const notice = await screen.findByRole('status')
    await waitFor(() => expect(notice).toHaveTextContent('not in your calendar yet'))

    await act(() => vi.advanceTimersByTimeAsync(20_000))
    expect(notice).toHaveTextContent('not in your calendar yet')

    await user.click(within(notice).getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText(/not in your calendar yet/)).not.toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})

test('a cancellation whose event could not be removed says so', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  api.state.calendarSync = 'failed'

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

  expect(await screen.findByRole('status')).toHaveTextContent(
    'Cancelled: Team sync, Sun 6 Dec 2026, 13:00 – 14:00. The event could not be removed from Google Calendar, so it is still there. Open the booking to try again.',
  )
  expect(screen.getByRole('status')).toHaveAttribute('data-tone', 'warning')
})

test('a failed calendar update shows in the details and can be tried again', async () => {
  const api = createFakeApi()
  api.addBooking({
    title: 'Team sync',
    start_at: at(TODAY, '13:00'),
    end_at: at(TODAY, '14:00'),
    calendar_sync: 'failed',
  })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  expect(await dialog.findByText('Not in your calendar yet')).toBeInTheDocument()
  api.state.calendarSync = 'synced'
  await user.click(dialog.getByRole('button', { name: 'Try again' }))

  expect(await dialog.findByText('In your calendar')).toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
  const retries = api.calls.filter((call) => call.method === 'POST' && call.path.endsWith('/calendar-sync'))
  expect(retries).toHaveLength(1)
  // The booking itself is untouched by a retry.
  expect(api.calls.filter((call) => call.method === 'DELETE')).toHaveLength(0)
})

test('a retry that fails again says the booking is still saved', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), calendar_sync: 'failed' })
  api.state.calendarSync = 'failed'
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(await dialog.findByRole('button', { name: 'Try again' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent(
    'Google Calendar still could not be updated. The booking itself is saved; try again later.',
  )
})

test('My Bookings marks bookings whose calendar has not caught up, and nothing else', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Failed one', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), calendar_sync: 'failed' })
  api.addBooking({ title: 'Pending one', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), calendar_sync: 'pending' })
  api.addBooking({ title: 'Synced one', start_at: at(TODAY, '16:00'), end_at: at(TODAY, '17:00'), calendar_sync: 'synced' })
  api.addBooking({ title: 'Sync off', start_at: at(TODAY, '17:00'), end_at: at(TODAY, '17:30') })
  renderApp('/bookings')

  expect(await screen.findByRole('button', { name: /Failed one/ })).toHaveTextContent('Google Calendar not updated')
  expect(screen.getByRole('button', { name: /Pending one/ })).toHaveTextContent('Google Calendar updating')
  expect(screen.getByRole('button', { name: /Synced one/ })).not.toHaveTextContent('Google Calendar')
  expect(screen.getByRole('button', { name: /Sync off/ })).not.toHaveTextContent('Google Calendar')
})

test('with sync off the details show no Google Calendar row', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  expect(await dialog.findByText('No description')).toBeInTheDocument()
  expect(dialog.queryByText('Google Calendar')).not.toBeInTheDocument()
})

test('the labels and notes for each state', () => {
  expect(calendarSyncLabel('synced')).toBe('In your calendar')
  expect(calendarSyncLabel('synced', true)).toBe('Removed from your calendar')
  expect(calendarSyncLabel('failed', true)).toBe('Not removed: still in your calendar')
  expect(calendarSyncTone('failed')).toBe('warning')
  expect(calendarSyncTone('pending')).toBe('success')
  expect(calendarSyncTone('synced')).toBe('success')
  expect(calendarSyncLabel('pending')).toMatch(/retried automatically/)
  expect(calendarSyncLabel('pending', true)).toBe('Removing from your calendar… (retried automatically)')
  expect(calendarSyncLabel('failed')).toBe('Not in your calendar yet')
  expect(calendarSyncLabel('disabled')).toBeNull()
  expect(calendarSyncLabel(null)).toBeNull()
  expect(calendarSyncNote('synced')).toBeNull()
  expect(calendarSyncNote(undefined)).toBeNull()
})

// --- Request timeout ---------------------------------------------------------------

afterEach(() => {
  vi.unstubAllGlobals()
})

test('every request carries a timeout, and a timed-out one says the change may be saved', async () => {
  const timeout = vi.spyOn(AbortSignal, 'timeout')
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      expect(init?.signal).toBeInstanceOf(AbortSignal)
      throw new DOMException('The operation timed out.', 'TimeoutError')
    }),
  )

  const failure = await apiRequest('/bookings', { method: 'POST', body: {} }).catch((error: unknown) => error)

  expect(timeout).toHaveBeenCalledWith(REQUEST_TIMEOUT_MS)
  expect(failure).toBeInstanceOf(ApiError)
  expect((failure as ApiError).kind).toBe('network')
  expect((failure as ApiError).message).toBe(WRITE_TIMEOUT_MESSAGE)
  expect((failure as ApiError).timedOut).toBe(true)
  timeout.mockRestore()
})

// --- Keeping pending states current ---------------------------------------------------

test('bookings are checked again only while a calendar update is pending', () => {
  const booking = (calendar_sync: CalendarSyncStatus | null) => ({ calendar_sync }) as Booking
  expect(pendingRefreshInterval(undefined)).toBe(false)
  expect(pendingRefreshInterval([])).toBe(false)
  expect(pendingRefreshInterval([booking('synced'), booking('failed'), booking('disabled'), booking(null)])).toBe(false)
  expect(pendingRefreshInterval([booking('synced'), booking('pending')])).toBe(CALENDAR_PENDING_REFRESH_MS)
  expect(pendingRefreshInterval(booking('pending'))).toBe(CALENDAR_PENDING_REFRESH_MS)
  expect(pendingRefreshInterval(booking('failed'))).toBe(false)
})

test('the calendar state in the details is announced when it changes', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), calendar_sync: 'failed' })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  const region = (await dialog.findByText('Not in your calendar yet')).closest('[aria-live]')
  expect(region).toHaveAttribute('aria-live', 'polite')
  api.state.calendarSync = 'synced'
  await user.click(dialog.getByRole('button', { name: 'Try again' }))
  expect(await within(region as HTMLElement).findByText('In your calendar')).toBeInTheDocument()
})
