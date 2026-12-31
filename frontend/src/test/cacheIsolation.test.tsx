import { focusManager, type QueryClient } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { apiRequest } from '../api/client'
import { SESSION_MARKER_KEY } from '../auth/sessionMarker'
import {
  at,
  createFakeApi,
  LAYLA,
  NOW,
  OMAR,
  PASSWORD,
  sessionChangedElsewhere,
  TODAY,
  type FakeApi,
} from './fakeApi'
import { renderApp } from './renderApp'

/**
 * One employee's cached data must never reach the next employee on the same
 * browser: it is cleared on logout, on login, on a 401, and whenever the
 * signed-in employee changes.
 */

const LAYLA_PRIVATE = 'Layla’s salary review'
const OMAR_MEETING = 'Omar’s planning'

const hasFocusSpies: { mockRestore(): void }[] = []

/** What document.hasFocus() reports (jsdom does not track real window focus). */
function windowFocused(focused: boolean) {
  hasFocusSpies.push(vi.spyOn(document, 'hasFocus').mockReturnValue(focused))
}

afterEach(() => {
  focusManager.setFocused(undefined)
  hasFocusSpies.splice(0).forEach((spy) => spy.mockRestore())
})

function withBookings(api: FakeApi) {
  api.addBooking({
    title: LAYLA_PRIVATE,
    description: 'Confidential notes',
    start_at: at('2026-12-08', '10:00'),
    end_at: at('2026-12-08', '11:00'),
  })
  api.addBooking({ title: OMAR_MEETING, start_at: at('2026-12-09', '10:00'), end_at: at('2026-12-09', '11:00'), mine: false })
}

async function signIn(user: UserEvent, email: string) {
  await user.type(await screen.findByLabelText('Work email'), email)
  await user.type(screen.getByLabelText('Password'), PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

/**
 * The day's schedule is on screen, not just the page: the heading renders before any
 * data, and the day is requested only once the room list has arrived.
 */
async function scheduleLoaded() {
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  await screen.findByRole('list', { name: 'Legend' })
}

/** The query keys still in the cache. */
function cachedKeys(queryClient: QueryClient): unknown[][] {
  return queryClient
    .getQueryCache()
    .getAll()
    .map((query) => [...query.queryKey])
}

function location() {
  return screen.getByTestId('location').textContent
}

// --- Logout ------------------------------------------------------------------------------

test('logging out clears the employee’s cached data', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { user, queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  expect(cachedKeys(queryClient)).toContainEqual(['bookings', 'mine', 'upcoming'])

  await user.click(screen.getByRole('button', { name: 'Log out' }))

  await screen.findByRole('button', { name: 'Sign in' })
  expect(cachedKeys(queryClient)).toEqual([['session']])
  expect(queryClient.getQueryData(['session'])).toBeNull()
})

// --- Login -------------------------------------------------------------------------------

test('logging in clears earlier cached data before the new employee’s data is shown', async () => {
  const api = createFakeApi({ loggedIn: false })
  withBookings(api)
  const { user, queryClient } = renderApp('/login')
  await screen.findByRole('button', { name: 'Sign in' })
  // Stale data from an earlier employee, however it got there.
  queryClient.setQueryData(['bookings', 'mine', 'upcoming'], [
    {
      id: 'stale',
      title: LAYLA_PRIVATE,
      description: 'Confidential notes',
      start_at: at('2026-12-08', '10:00'),
      end_at: at('2026-12-08', '11:00'),
      status: 'confirmed',
      created_at: at(TODAY, '08:00'),
      updated_at: at(TODAY, '08:00'),
    },
  ])
  const releaseBookings = api.hold('GET', '/bookings/mine')

  await signIn(user, OMAR.email)
  await screen.findByText('Omar Test') // signed in as Omar
  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'My Bookings' }))

  // While Omar's own list is still loading, Layla's never appears.
  expect(await screen.findByText('Loading your bookings…')).toBeInTheDocument()
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()

  releaseBookings()
  expect(await screen.findByRole('button', { name: new RegExp(OMAR_MEETING) })).toBeInTheDocument()
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
})

test('a failed login does not clear anything or count as a lost session', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user, queryClient } = renderApp('/login')
  await screen.findByRole('button', { name: 'Sign in' })
  queryClient.setQueryData(['availability', TODAY], { kept: true })

  await user.type(screen.getByLabelText('Work email'), LAYLA.email)
  await user.type(screen.getByLabelText('Password'), 'wrong-password-123')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password.')
  expect(queryClient.getQueryData(['availability', TODAY])).toEqual({ kept: true })
  expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/login')).toHaveLength(1)
})

// --- 401 ---------------------------------------------------------------------------------

test('a 401 ends the session, clears cached data, and the next employee never sees it', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { user, queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })

  api.expireSession()
  await user.click(screen.getByRole('button', { name: 'Past & cancelled' })) // this request gets 401

  await screen.findByRole('button', { name: 'Sign in' })
  expect(screen.getByRole('status')).toHaveTextContent('Your session has ended. Please sign in again.')
  expect(cachedKeys(queryClient)).toEqual([['session']])
  expect(queryClient.getQueryData(['session'])).toBeNull()

  // Omar signs in on the same tab and is returned to the page Layla was on.
  const releaseBookings = api.hold('GET', '/bookings/mine')
  await signIn(user, OMAR.email)
  await waitFor(() => expect(location()).toBe('/bookings?scope=past'))
  expect(screen.getByText('Omar Test')).toBeInTheDocument()
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
  releaseBookings()
  await screen.findByText(/You have no past bookings/)
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
})

test('repeated 401s do not loop or keep clearing', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  let sessionUpdates = 0
  const unsubscribe = queryClient.getQueryCache().subscribe((event) => {
    if (event.type === 'updated' && event.query.queryKey[0] === 'session') sessionUpdates += 1
  })

  api.expireSession()
  await act(async () => {
    await Promise.allSettled([
      apiRequest('/bookings/mine'),
      apiRequest('/bookings/mine?scope=past'),
      apiRequest(`/availability?date=${TODAY}`),
      apiRequest('/bookings/mine'),
    ])
  })

  await screen.findByRole('button', { name: 'Sign in' })
  // The sign-in page asks once whether registration is on (a public request).
  // Let it finish first, so the count below measures only what follows.
  await waitFor(() => expect(api.callsTo('GET', '/auth/registration')).toHaveLength(1))
  const requestsAfterRedirect = api.calls.length
  await new Promise((resolve) => setTimeout(resolve, 100))

  expect(api.callsTo('GET', '/auth/registration')).toHaveLength(1) // asked once, not in a loop

  expect(sessionUpdates).toBe(1) // signed out once, not once per 401
  expect(api.calls.length).toBe(requestsAfterRedirect) // nothing keeps re-requesting
  expect(location()).toBe('/login')
  expect(cachedKeys(queryClient)).toEqual([['session']])
  unsubscribe()
})

// --- Other errors keep the session --------------------------------------------------------

test.each([400, 403, 404, 409, 500])(
  'a %i answer keeps the session and the cached data',
  async (status) => {
    const api = createFakeApi()
    withBookings(api)
    const { user, queryClient } = renderApp('/bookings')
    const row = await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
    const keysBefore = cachedKeys(queryClient)
    const bookingId = api.state.bookings[0].id
    api.fail('DELETE', `/bookings/${bookingId}`, { status, detail: `Refused with ${status}` })

    await user.click(row)
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
    await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

    expect(await dialog.findByRole('alert')).toBeInTheDocument()
    expect(location()).toBe('/bookings')
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument() // still signed in
    expect(queryClient.getQueryData(['session'])).toEqual(LAYLA)
    for (const key of keysBefore) expect(cachedKeys(queryClient)).toContainEqual(key)
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument()
  },
)

// --- Session restoration and identity changes --------------------------------------------

test('after a refresh the session is restored and the employee’s data loads', async () => {
  const api = createFakeApi()
  withBookings(api)
  const first = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  first.unmount() // the page is reloaded: a new, empty cache

  renderApp('/bookings')

  expect(await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })).toBeInTheDocument()
  expect(screen.getByText('Layla Test')).toBeInTheDocument()
  expect(location()).toBe('/bookings')
})


// --- Returning to the tab: identity is confirmed first --------------------------------------

const STANDUP = 'Layla’s standup'

/** The employee switches to another tab or window and comes back. */
function leaveAndReturn() {
  act(() => {
    window.dispatchEvent(new Event('blur'))
    window.dispatchEvent(new Event('focus'))
  })
}

/** Waits until the (re-mounted, visible) page header names this employee. */
async function signedInAs(name: string) {
  await waitFor(() => expect(within(screen.getByRole('banner')).getByText(name)).toBeInTheDocument())
}

/** Position of the most recent request to this endpoint, or -1. */
function lastIndexOf(api: FakeApi, method: string, path: string): number {
  let last = -1
  api.calls.forEach((call, index) => {
    if (call.method === method && call.path === path) last = index
  })
  return last
}

test('when another tab signs someone else in, A’s schedule stays hidden until B is confirmed', async () => {
  const api = createFakeApi()
  api.addBooking({ title: STANDUP, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  renderApp('/')
  const asSeenByLayla = await screen.findByRole('button', { name: new RegExp(STANDUP) })
  expect(asSeenByLayla).toHaveTextContent('Yours')
  expect(asSeenByLayla).toHaveAccessibleName(new RegExp('your booking'))

  api.switchEmployeeElsewhere(OMAR) // the shared cookie now belongs to Omar
  const releaseIdentity = api.hold('GET', '/auth/me')
  const scheduleRequests = api.callsTo('GET', '/availability').length
  leaveAndReturn()

  // While the identity is being checked: the loading state, and none of A's schedule.
  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: new RegExp(STANDUP), hidden: true })).not.toBeVisible()
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests) // not refreshed yet

  const releaseSchedule = api.hold('GET', '/availability')
  releaseIdentity()

  // B is confirmed: fresh pages, and B's schedule is fetched only now.
  await signedInAs('Omar Test')
  expect(await screen.findByText('Loading the schedule…')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: new RegExp(STANDUP), hidden: true })).toBeNull()
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )

  releaseSchedule()
  const asSeenByOmar = await screen.findByRole('button', { name: new RegExp(STANDUP) })
  expect(asSeenByOmar).toHaveTextContent('Layla Test')
  expect(asSeenByOmar).not.toHaveTextContent('Yours') // B's view, not A's cached one
  expect(asSeenByOmar).toHaveAccessibleName(new RegExp('booked by Layla Test'))
})

test('when another tab signs someone else in, B never sees A’s private bookings', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })

  api.switchEmployeeElsewhere(OMAR)
  const releaseBookings = api.hold('GET', '/bookings/mine')
  leaveAndReturn()

  await signedInAs('Omar Test')
  expect(await screen.findByText('Loading your bookings…')).toBeInTheDocument()
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
  expect(queryClient.getQueryData(['bookings', 'mine', 'upcoming'])).toBeUndefined()
  releaseBookings()
  expect(await screen.findByRole('button', { name: new RegExp(OMAR_MEETING) })).toBeInTheDocument()
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
})

test('when the session ended in another tab, returning signs this tab out', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })

  api.expireSession() // signed out elsewhere, or expired
  leaveAndReturn()

  await screen.findByRole('button', { name: 'Sign in' })
  expect(screen.getByRole('status')).toHaveTextContent('Your session has ended. Please sign in again.')
  expect(cachedKeys(queryClient)).toEqual([['session']])
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
})

test('an ordinary return keeps the page on screen, with focus where it was, while the identity is re-checked', async () => {
  const api = createFakeApi()
  withBookings(api)
  renderApp('/bookings')
  const row = await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  const past = screen.getByRole('button', { name: 'Past & cancelled' })
  act(() => past.focus())
  const listRequests = api.callsTo('GET', '/bookings/mine').length
  const identityChecks = api.callsTo('GET', '/auth/me').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()

  // The check is on its way, and the page was never taken away meanwhile.
  await waitFor(() => expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 1))
  await sleep(50)
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
  expect(row).toBeVisible()
  expect(row.closest('[inert]')).toBeNull()
  expect(past).toHaveFocus()

  releaseIdentity()
  await waitFor(() => expect(focusManager.isFocused()).toBe(true)) // confirmed
  expect(screen.getByRole('button', { name: new RegExp(LAYLA_PRIVATE) })).toBe(row) // never remounted
  expect(past).toHaveFocus()
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(listRequests) // nothing reloaded
})

test('an ordinary return still signs out, and clears everything, if the session has ended', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  api.expireSession()
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()
  await sleep(50)
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument() // nothing says anyone else signed in
  releaseIdentity()

  await screen.findByRole('button', { name: 'Sign in' })
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
  expect(cachedKeys(queryClient)).toEqual([['session']])
})

test('a sign-in or sign-out in another tab hides the page until the identity is confirmed, even for the same employee', async () => {
  const api = createFakeApi()
  withBookings(api)
  renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  const listRequests = api.callsTo('GET', '/bookings/mine').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  sessionChangedElsewhere() // e.g. signed out and in again there
  leaveAndReturn()
  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(
    screen.getByRole('button', { name: new RegExp(LAYLA_PRIVATE), hidden: true }),
  ).not.toBeVisible()
  releaseIdentity()

  const row = await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  expect(row).toBeVisible()
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
  expect(screen.queryByText('Loading your bookings…')).not.toBeInTheDocument()
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(listRequests) // nothing reloaded
})

test('the schedule still refreshes on return, but only after the identity is confirmed', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000)) // the schedule is now stale
  const scheduleRequests = api.callsTo('GET', '/availability').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests)

  releaseIdentity()
  await waitFor(() =>
    expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests + 1),
  )
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )
})

test('several focus events in a row share one identity check', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  const identityChecks = api.callsTo('GET', '/auth/me').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()
  leaveAndReturn()
  windowFocused(true) // the tab is shown in the window that has focus
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
  releaseIdentity()

  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 1)
})

test('once another tab’s sign-in has been checked, later returns are ordinary again', async () => {
  const api = createFakeApi()
  withBookings(api)
  renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })

  sessionChangedElsewhere()
  leaveAndReturn()
  await waitFor(() => expect(focusManager.isFocused()).toBe(true))

  const releaseIdentity = api.hold('GET', '/auth/me')
  leaveAndReturn()
  await sleep(50)
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: new RegExp(LAYLA_PRIVATE) })).toBeVisible()
  releaseIdentity()
})

test('a sign-in in another tab while a check is already in flight hides the page at the next return', async () => {
  const api = createFakeApi()
  withBookings(api)
  renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn() // an ordinary return: visible, check in flight
  await sleep(20)
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
  api.switchEmployeeElsewhere(OMAR)
  leaveAndReturn() // back again, now after someone else signed in

  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: new RegExp(LAYLA_PRIVATE), hidden: true })).not.toBeVisible()
  releaseIdentity()
  await signedInAs('Omar Test')
  expect(screen.queryByText(LAYLA_PRIVATE)).not.toBeInTheDocument()
})

test.each([
  { label: 'cannot be read', method: 'getItem' as const },
  { label: 'cannot be written', method: 'setItem' as const },
])('where browser storage $label, every return hides the page until confirmed, as before', async ({ method }) => {
  const storage = vi.spyOn(Storage.prototype, method).mockImplementation(() => {
    throw new DOMException('The operation is insecure.', 'SecurityError')
  })
  hasFocusSpies.push(storage) // restored after the test
  const api = createFakeApi()
  withBookings(api)
  renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()

  expect(await screen.findByText('Loading…')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: new RegExp(LAYLA_PRIVATE), hidden: true })).not.toBeVisible()
  releaseIdentity()
  expect(await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })).toBeVisible()
})

test('signing in and signing out each leave a new marker for the other tabs', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await screen.findByRole('button', { name: 'Sign in' })
  const before = localStorage.getItem(SESSION_MARKER_KEY)

  await signIn(user, LAYLA.email)
  await screen.findByText('Layla Test')
  const signedIn = localStorage.getItem(SESSION_MARKER_KEY)
  expect(signedIn).not.toBe(before)

  await user.click(screen.getByRole('button', { name: 'Log out' }))
  await screen.findByRole('button', { name: 'Sign in' })
  expect(localStorage.getItem(SESSION_MARKER_KEY)).not.toBe(signedIn)
})

// --- A failed identity check ----------------------------------------------------------------

/** Node's process (tests run in Node), typed locally: the app's TypeScript setup has no Node types. */
const nodeProcess = (
  globalThis as unknown as {
    process: {
      on(event: 'unhandledRejection', listener: (reason: unknown) => void): void
      off(event: 'unhandledRejection', listener: (reason: unknown) => void): void
    }
  }
).process

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

test.each([
  { route: '/', failure: 'network' as const, label: 'schedule, network failure' },
  { route: '/bookings', failure: { status: 500 }, label: 'my bookings, server error' },
])('a failed identity check keeps data hidden and nothing refreshing ($label)', async ({ route, failure }) => {
  const rejections: unknown[] = []
  const onRejection = (reason: unknown) => rejections.push(reason)
  nodeProcess.on('unhandledRejection', onRejection)
  try {
    const api = createFakeApi()
    withBookings(api)
    api.addBooking({ title: STANDUP, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
    renderApp(route)
    const ownData = new RegExp(route === '/' ? STANDUP : LAYLA_PRIVATE)
    await screen.findByRole('button', { name: ownData })
    vi.setSystemTime(new Date(Date.parse(NOW) + 16_000)) // everything is stale now
    const schedule = api.callsTo('GET', '/availability').length
    const bookings = api.callsTo('GET', '/bookings/mine').length
    api.fail('GET', '/auth/me', failure, 'always')

    leaveAndReturn()
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
    await sleep(100)
    leaveAndReturn() // coming back again while the server is still unreachable
    await sleep(100)

    expect(screen.queryByRole('button', { name: ownData, hidden: true })).toBeNull() // hidden
    expect(api.callsTo('GET', '/availability')).toHaveLength(schedule) // nothing refreshed
    expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(bookings)
    expect(focusManager.isFocused()).toBe(false) // focus refreshes stay paused
    expect(rejections).toEqual([])
  } finally {
    nodeProcess.off('unhandledRejection', onRejection)
  }
})

test('after a failed check, Try again confirms the identity before refreshes resume', async () => {
  const api = createFakeApi()
  api.addBooking({ title: STANDUP, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/')
  await screen.findByRole('button', { name: new RegExp(STANDUP) })
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000))
  api.fail('GET', '/auth/me', 'network', 'always')
  leaveAndReturn()
  await screen.findByRole('button', { name: 'Try again' })
  const scheduleBeforeRetry = api.callsTo('GET', '/availability').length

  api.recover('GET', '/auth/me')
  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('button', { name: new RegExp(STANDUP) })).toBeVisible()
  expect(focusManager.isFocused()).toBe(true) // focus refreshes are back on
  // The schedule was loaded again only after /auth/me confirmed who is signed in.
  expect(api.callsTo('GET', '/availability').length).toBeGreaterThan(scheduleBeforeRetry)
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )

  // And returning to the tab later refreshes the schedule normally again.
  vi.setSystemTime(new Date(Date.parse(NOW) + 40_000))
  const scheduleAfterRetry = api.callsTo('GET', '/availability').length
  leaveAndReturn()
  await waitFor(() =>
    expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleAfterRetry + 1),
  )
})

test('after a failed check, a Try again that finds no session signs out properly', async () => {
  const api = createFakeApi()
  withBookings(api)
  const { user, queryClient } = renderApp('/bookings')
  await screen.findByRole('button', { name: new RegExp(LAYLA_PRIVATE) })
  api.fail('GET', '/auth/me', 'network', 'always')
  leaveAndReturn()
  await screen.findByRole('button', { name: 'Try again' })

  api.recover('GET', '/auth/me')
  api.expireSession()
  await user.click(screen.getByRole('button', { name: 'Try again' }))

  await screen.findByRole('button', { name: 'Sign in' })
  expect(screen.getByRole('status')).toHaveTextContent('Your session has ended. Please sign in again.')
  expect(cachedKeys(queryClient)).toEqual([['session']])
})

test('repeated returns while the check is failing still share one identity check', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  const identityChecks = api.callsTo('GET', '/auth/me').length
  api.fail('GET', '/auth/me', 'network', 'always')
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()
  leaveAndReturn()
  windowFocused(true) // the tab is shown in the window that has focus
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
  releaseIdentity()

  await screen.findByRole('button', { name: 'Try again' })
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 1)
})

// --- Leaving the window while the identity is being checked -------------------------------

function leaveWindow() {
  act(() => {
    window.dispatchEvent(new Event('blur'))
  })
}

function returnToWindow() {
  act(() => {
    window.dispatchEvent(new Event('focus'))
  })
}

test('leaving the window while /auth/me is pending: its success does not reactivate focus', async () => {
  const api = createFakeApi()
  api.addBooking({ title: STANDUP, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  renderApp('/')
  await screen.findByRole('button', { name: new RegExp(STANDUP) })
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000)) // the schedule would refresh on focus
  const scheduleRequests = api.callsTo('GET', '/availability').length
  const identityChecks = api.callsTo('GET', '/auth/me').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn() // back to this window: /auth/me starts
  leaveWindow() // ... and off to another window before it answers
  releaseIdentity()

  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  await sleep(100)
  expect(focusManager.isFocused()).toBe(false) // the late success did not undo the blur
  expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests) // no refresh

  // Coming back checks the identity again, and only then refreshes the schedule.
  returnToWindow()
  await waitFor(() => expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests + 1))
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 2)
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )
  expect(focusManager.isFocused()).toBe(true)
})

test('leaving the window while a Try again is pending: its success does not reactivate focus', async () => {
  const api = createFakeApi()
  api.addBooking({ title: STANDUP, start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/')
  await screen.findByRole('button', { name: new RegExp(STANDUP) })
  api.fail('GET', '/auth/me', 'network', 'always')
  leaveAndReturn()
  await screen.findByRole('button', { name: 'Try again' })

  api.recover('GET', '/auth/me')
  const identityChecks = api.callsTo('GET', '/auth/me').length
  const releaseIdentity = api.hold('GET', '/auth/me')
  await user.click(screen.getByRole('button', { name: 'Try again' }))
  leaveWindow() // off to another window while the retry is in flight
  releaseIdentity()

  // The identity is confirmed, so the page is back, but this window stays unfocused.
  expect(await screen.findByRole('button', { name: new RegExp(STANDUP) })).toBeVisible()
  await sleep(100)
  expect(focusManager.isFocused()).toBe(false)
  const scheduleWhileAway = api.callsTo('GET', '/availability').length

  // Later, with the schedule stale, coming back checks again before refreshing.
  vi.setSystemTime(new Date(Date.parse(NOW) + 40_000))
  returnToWindow()
  await waitFor(() => expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleWhileAway + 1))
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 2)
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )
  expect(focusManager.isFocused()).toBe(true)
})

test('a window left before its check fails stays paused, and the next return checks again', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000))
  const scheduleRequests = api.callsTo('GET', '/availability').length
  api.fail('GET', '/auth/me', 'network', 'once')
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn()
  leaveWindow()
  releaseIdentity()
  await screen.findByRole('button', { name: 'Try again' })
  expect(focusManager.isFocused()).toBe(false)

  returnToWindow() // the server is reachable again
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  await waitFor(() => expect(focusManager.isFocused()).toBe(true))
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )
  expect(api.callsTo('GET', '/availability').length).toBeGreaterThan(scheduleRequests)
})

test('a visible but unfocused window does not resume refreshes until it really gets focus', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000)) // the schedule would refresh on focus
  const scheduleRequests = api.callsTo('GET', '/availability').length
  const identityChecks = api.callsTo('GET', '/auth/me').length

  leaveWindow() // the employee is using another window ...
  windowFocused(false)
  act(() => {
    document.dispatchEvent(new Event('visibilitychange')) // ... while this one becomes visible
  })
  await sleep(100)

  expect(focusManager.isFocused()).toBe(false)
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks) // no check started
  expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests) // no refresh

  windowFocused(true)
  returnToWindow() // a genuine focus
  await waitFor(() => expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests + 1))
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(identityChecks + 1)
  expect(lastIndexOf(api, 'GET', '/availability')).toBeGreaterThan(
    lastIndexOf(api, 'GET', '/auth/me'),
  )
  expect(focusManager.isFocused()).toBe(true)
})

test('becoming visible without focus during a pending check stops it restoring focus', async () => {
  const api = createFakeApi()
  renderApp('/')
  await scheduleLoaded()
  vi.setSystemTime(new Date(Date.parse(NOW) + 16_000))
  const scheduleRequests = api.callsTo('GET', '/availability').length
  const releaseIdentity = api.hold('GET', '/auth/me')

  leaveAndReturn() // check starts
  windowFocused(false)
  act(() => {
    document.dispatchEvent(new Event('visibilitychange')) // visible, but focus is elsewhere
  })
  releaseIdentity()

  await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
  await sleep(100)
  expect(focusManager.isFocused()).toBe(false)
  expect(api.callsTo('GET', '/availability')).toHaveLength(scheduleRequests)
})
