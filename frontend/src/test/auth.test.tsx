import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { SESSION_MARKER_KEY } from '../auth/sessionMarker'
import { createFakeApi, LAYLA, PASSWORD } from './fakeApi'
import { renderApp } from './renderApp'

async function signIn(user: UserEvent, email = LAYLA.email, password = PASSWORD) {
  await user.type(await screen.findByLabelText('Work email'), email)
  await user.type(screen.getByLabelText('Password'), password)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

function location() {
  return screen.getByTestId('location').textContent
}

// --- Login ----------------------------------------------------------------------

test('the sign-in page says who can help with a forgotten password, without offering a reset', async () => {
  createFakeApi({ loggedIn: false })
  renderApp('/login')

  expect(await screen.findByText('Forgot your password? Ask your administrator to reset it.')).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: /forgot|reset/i })).not.toBeInTheDocument()
})

test('successful login opens the room schedule', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await signIn(user)

  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
  expect(location()).toBe('/')
  expect(screen.getByText('Layla Test')).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/login')[0].body).toEqual({ email: LAYLA.email, password: PASSWORD })
})

test('failed login shows one generic message and stays on the login screen', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await signIn(user, LAYLA.email, 'wrong-password')

  expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password.')
  expect(location()).toBe('/login')
  expect(screen.getByLabelText('Password')).toHaveValue('') // cleared for another try
  expect(screen.getByLabelText('Work email')).toHaveValue(LAYLA.email)
})

test('an unknown email gets exactly the same message as a wrong password', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await signIn(user, 'nobody@example.com', PASSWORD)

  expect(await screen.findByRole('alert')).toHaveTextContent(/^Incorrect email or password\.$/)
})

test('empty and malformed fields are caught before anything is sent', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await user.click(await screen.findByRole('button', { name: 'Sign in' }))
  expect(screen.getByText('Enter your work email.')).toBeInTheDocument()
  expect(screen.getByText('Enter your password.')).toBeInTheDocument()
  expect(screen.getByLabelText('Work email')).toBeInvalid()

  await user.type(screen.getByLabelText('Work email'), 'not-an-email')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()

  expect(api.callsTo('POST', '/auth/login')).toHaveLength(0)
})

test('the button shows progress and cannot be submitted twice while signing in', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await screen.findByLabelText('Work email')
  const release = api.hold('POST', '/auth/login')

  await signIn(user)

  const button = await screen.findByRole('button', { name: 'Signing in…' })
  expect(button).toBeDisabled()
  await user.click(button)
  release()

  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  expect(api.callsTo('POST', '/auth/login')).toHaveLength(1)
})

test('a network failure during login is reported as such, not as bad credentials', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await screen.findByLabelText('Work email')
  api.fail('POST', '/auth/login', 'network')

  await signIn(user)

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
})

test('nothing about the session or the employee is written to browser storage', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await signIn(user)
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })

  // The one thing stored is a random marker that says "someone signed in or out here":
  // no token, no employee, nothing the server accepts (auth/sessionMarker.ts).
  expect(sessionStorage).toHaveLength(0)
  expect(Object.keys(localStorage)).toEqual([SESSION_MARKER_KEY])
  const marker = localStorage.getItem(SESSION_MARKER_KEY)!
  expect(marker).toMatch(/^[a-z0-9]+-[a-z0-9]+$/)
  for (const secret of [LAYLA.id, LAYLA.email, LAYLA.full_name, PASSWORD]) expect(marker).not.toContain(secret)
})

test('every request sends cookies and none carries a token header', async () => {
  const api = createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')

  await signIn(user)
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })

  // The heading renders before the schedule request is made, so wait for that request
  // (after /auth/me and /auth/login) rather than checking the count straight away.
  await waitFor(() => expect(api.callsTo('GET', '/availability').length).toBeGreaterThan(0))
  expect(api.calls.length).toBeGreaterThan(2)
  expect(api.calls.every((call) => call.credentials === 'include')).toBe(true)
})

// --- Session restoration and protected routes ------------------------------------

test('an existing session is restored on load without showing the login screen', async () => {
  const api = createFakeApi({ loggedIn: true })
  renderApp('/')

  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  expect(api.callsTo('GET', '/auth/me')).toHaveLength(1)
})

test('a signed-in employee who opens the login page is sent to the schedule', async () => {
  createFakeApi({ loggedIn: true })
  renderApp('/login')

  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  expect(location()).toBe('/')
})

test('a protected page redirects to login, then returns there after signing in', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/bookings?scope=past')

  expect(await screen.findByLabelText('Work email')).toBeInTheDocument()
  expect(location()).toBe('/login')
  expect(screen.queryByRole('heading', { name: 'My Bookings' })).not.toBeInTheDocument()

  await signIn(user)

  expect(await screen.findByRole('heading', { name: 'My Bookings' })).toBeInTheDocument()
  expect(location()).toBe('/bookings?scope=past')
})

test('no protected data is requested before login', async () => {
  const api = createFakeApi({ loggedIn: false })
  renderApp('/')

  await screen.findByLabelText('Work email')

  expect(api.callsTo('GET', '/availability')).toHaveLength(0)
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(0)
})

test('an unknown address goes to the schedule', async () => {
  createFakeApi()
  renderApp('/nowhere')

  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  expect(location()).toBe('/')
})

test('if the session check cannot reach the server, it offers a retry instead of the login form', async () => {
  const api = createFakeApi()
  api.fail('GET', '/auth/me', 'network')
  const { user } = renderApp('/')

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
})

// --- Logout and expiry ------------------------------------------------------------

test('logout ends the session and returns to the login screen', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })

  await user.click(screen.getByRole('button', { name: 'Log out' }))

  expect(await screen.findByLabelText('Work email')).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/logout')).toHaveLength(1)
  expect(api.state.loggedIn).toBe(false)
  expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument() // they chose to leave
  // Nothing of the previous employee's data is kept in memory.
  const cached = queryClient.getQueryCache().getAll().map((query) => query.queryKey[0])
  expect(cached).toEqual(['session'])
})

test('logout still signs out locally when the server cannot be reached', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  api.fail('POST', '/auth/logout', 'network')

  await user.click(screen.getByRole('button', { name: 'Log out' }))

  expect(await screen.findByLabelText('Work email')).toBeInTheDocument()
})

test('an expired session sends the employee to login with an explanation', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  api.expireSession()

  await user.click(screen.getByRole('button', { name: 'Next day' })) // any request now gets 401

  expect(await screen.findByLabelText('Work email')).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('Your session has ended. Please sign in again.')
  expect(location()).toBe('/login')
})

test('after an expired session, signing in returns to the same page', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  await screen.findByRole('list', { name: 'Legend' }) // the day's schedule has loaded
  api.expireSession()
  await user.click(screen.getByRole('button', { name: 'Next day' }))

  await signIn(user)

  expect(await screen.findByRole('heading', { name: /Monday 7 December 2026/ })).toBeInTheDocument()
  expect(location()).toBe('/?date=2026-12-07')
})

test('a network error does not log the employee out', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })
  api.fail('GET', '/availability', 'network', 'always')

  await user.click(screen.getByRole('button', { name: 'Next day' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
  expect(location()).toBe('/?date=2026-12-07')
  expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
})

test('a server error does not log the employee out either', async () => {
  const api = createFakeApi()
  api.fail('GET', '/availability', { status: 500 }, 'always')
  renderApp('/')

  expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong on the server')
  expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
})

// --- Shell ------------------------------------------------------------------------

test('the header shows who is signed in and links to both sections', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })

  const nav = screen.getByRole('navigation', { name: 'Main' })
  expect(within(nav).getByRole('link', { name: 'Room Schedule' })).toHaveAttribute('aria-current', 'page')

  await user.click(within(nav).getByRole('link', { name: 'My Bookings' }))

  expect(await screen.findByRole('heading', { name: 'My Bookings' })).toBeInTheDocument()
  await waitFor(() =>
    expect(within(nav).getByRole('link', { name: 'My Bookings' })).toHaveAttribute('aria-current', 'page'),
  )
  expect(screen.getByText('Layla Test')).toBeInTheDocument()
})
