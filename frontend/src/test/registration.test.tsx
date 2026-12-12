import { screen, waitFor, within } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { createFakeApi, LINK_INVALID, PASSWORD, REGISTER_REQUESTED } from './fakeApi'
import { renderApp } from './renderApp'

const NEW_PASSWORD = 'a-brand-new-passphrase'

function location() {
  return screen.getByTestId('location').textContent
}

function signedOutWithRegistration() {
  const api = createFakeApi({ loggedIn: false })
  api.state.registrationEnabled = true
  return api
}

// --- Sign in links to Sign up ----------------------------------------------------------

test('the sign-in page offers Sign up when registration is on', async () => {
  signedOutWithRegistration()
  const { user } = renderApp('/login')

  await user.click(await screen.findByRole('link', { name: 'Sign up' }))

  expect(await screen.findByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
  expect(location()).toBe('/signup')
})

test('with registration off the sign-in page has no Sign up link', async () => {
  const api = createFakeApi({ loggedIn: false })
  renderApp('/login')
  await screen.findByLabelText('Work email')
  await waitFor(() => expect(api.callsTo('GET', '/auth/registration')).toHaveLength(1))

  expect(screen.queryByRole('link', { name: 'Sign up' })).not.toBeInTheDocument()
})

test('the sign-up page is closed when registration is off', async () => {
  const api = createFakeApi({ loggedIn: false })
  renderApp('/signup')

  expect(await screen.findByRole('heading', { name: 'Registration is closed' })).toBeInTheDocument()
  expect(screen.queryByLabelText('Work email')).not.toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/register')).toHaveLength(0)
})

// --- Asking for an account ---------------------------------------------------------------

test('sign-up checks its fields before sending anything', async () => {
  const api = signedOutWithRegistration()
  const { user } = renderApp('/signup')
  await screen.findByRole('heading', { name: 'Create your account' })

  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))
  expect(screen.getByText('Enter your full name.')).toBeInTheDocument()
  expect(screen.getByText('Enter your work email.')).toBeInTheDocument()

  await user.type(screen.getByLabelText('Full name'), 'Sara Supervisor')
  await user.type(screen.getByLabelText('Work email'), 'not-an-email')
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))
  expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()

  expect(api.callsTo('POST', '/auth/register')).toHaveLength(0)
})

test('sign-up asks for no password and always ends on the same check-your-email screen', async () => {
  const api = signedOutWithRegistration()
  const { user } = renderApp('/signup')
  await screen.findByRole('heading', { name: 'Create your account' })
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument() // chosen after verifying

  await user.type(screen.getByLabelText('Full name'), '  Sara Supervisor ')
  await user.type(screen.getByLabelText('Work email'), ' sara@example.com ')
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))

  expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
  expect(screen.getByText(REGISTER_REQUESTED)).toBeInTheDocument()
  expect(screen.getByText('sara@example.com')).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/register').map((call) => call.body)).toEqual([
    { full_name: 'Sara Supervisor', email: 'sara@example.com' },
  ])
})

// --- Resending the confirmation email -----------------------------------------------------

const SARA = { full_name: 'Sara Supervisor', email: 'sara@example.com' }
const TOO_MANY = 'Too many registration requests. Please wait and try again.'

async function askForLink(api: ReturnType<typeof signedOutWithRegistration>) {
  const view = renderApp('/signup')
  const { user } = view
  await user.type(await screen.findByLabelText('Full name'), SARA.full_name)
  await user.type(screen.getByLabelText('Work email'), SARA.email)
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))
  await screen.findByRole('heading', { name: 'Check your email' })
  expect(api.callsTo('POST', '/auth/register')).toHaveLength(1)
  return view
}

/** Moves the (faked) clock on; the countdown notices on its next one-second tick. */
function secondsPass(seconds: number) {
  vi.setSystemTime(Date.now() + seconds * 1000)
}

const resendButton = () => screen.getByRole('button', { name: 'Resend confirmation email' })

// During the cooldown the button is aria-disabled (it keeps focus), never natively disabled.
function expectUnavailable(button: HTMLElement) {
  expect(button).toHaveAttribute('aria-disabled', 'true')
  expect(button).not.toBeDisabled()
}
function expectAvailable(button: HTMLElement) {
  expect(button).not.toHaveAttribute('aria-disabled')
  expect(button).toBeEnabled()
}

test('sending the first request moves focus to the Check your email heading', async () => {
  const api = signedOutWithRegistration()
  await askForLink(api)

  const heading = screen.getByRole('heading', { name: 'Check your email' })
  await waitFor(() => expect(heading).toHaveFocus())
  expect(heading).toHaveAttribute('tabindex', '-1') // focusable from code, not a Tab stop
})

test('the cooldown blocks the resend by keyboard and by pointer, keeping focus on the button', async () => {
  const api = signedOutWithRegistration()
  const { user } = await askForLink(api)

  resendButton().focus()
  await user.keyboard('{Enter}')
  await user.keyboard(' ')
  await user.click(resendButton())

  expect(api.callsTo('POST', '/auth/register')).toHaveLength(1) // only the first request
  expect(resendButton()).toHaveFocus()
  expectUnavailable(resendButton())
})

test('resending by keyboard keeps focus on the button, which works again after the countdown', async () => {
  const api = signedOutWithRegistration()
  const { user } = await askForLink(api)
  secondsPass(60)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })

  resendButton().focus()
  await user.keyboard('{Enter}')

  expect(
    await screen.findByText('If this address can be registered, another email is on its way.'),
  ).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/register')).toHaveLength(2)
  expect(resendButton()).toHaveFocus() // not dropped to the page
  expectUnavailable(resendButton())
  expect(resendButton()).toHaveAccessibleDescription('You can resend in 1:00')

  secondsPass(60)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })
  expect(resendButton()).toHaveFocus()
  await user.keyboard('{Enter}')
  await waitFor(() => expect(api.callsTo('POST', '/auth/register')).toHaveLength(3))
})

test('resending waits 60 seconds after a request, with a visible countdown', async () => {
  const api = signedOutWithRegistration()
  await askForLink(api)

  expectUnavailable(resendButton())
  expect(screen.getByText('You can resend in 1:00')).toBeInTheDocument()
  expect(resendButton()).toHaveAccessibleDescription('You can resend in 1:00')

  secondsPass(59)
  expect(await screen.findByText('You can resend in 0:01', {}, { timeout: 2500 })).toBeInTheDocument()
  expectUnavailable(resendButton())

  secondsPass(1)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })
  expect(screen.queryByText(/You can resend in/)).not.toBeInTheDocument()
})

test('resending repeats the same request, says so generically and starts a new wait', async () => {
  const api = signedOutWithRegistration()
  const { user } = await askForLink(api)
  secondsPass(60)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })

  await user.click(resendButton())

  expect(
    await screen.findByText('If this address can be registered, another email is on its way.'),
  ).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/register').map((call) => call.body)).toEqual([SARA, SARA])
  expectUnavailable(resendButton())
  expect(screen.getByText('You can resend in 1:00')).toBeInTheDocument()
  // Earlier links are not withdrawn by a new one.
  expect(screen.getByText(/Links from earlier emails keep working until they expire/)).toBeInTheDocument()
})

test('the name and email stay in memory only, never in the address or browser storage', async () => {
  const api = signedOutWithRegistration()
  await askForLink(api)

  expect(location()).toBe('/signup')
  const stored = JSON.stringify({ ...window.localStorage }) + JSON.stringify({ ...window.sessionStorage })
  expect(stored).not.toContain('sara')
  expect(stored).not.toContain('Supervisor')
})

test('a refused resend shows the wait the server asked for and holds the button that long', async () => {
  const api = signedOutWithRegistration()
  const { user } = await askForLink(api)
  secondsPass(60)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })
  api.fail('POST', '/auth/register', { status: 429, detail: TOO_MANY, headers: { 'Retry-After': '840' } })

  await user.click(resendButton())

  expect(
    await screen.findByText('Too many requests for now. You can try again in about 14 minutes.'),
  ).toBeInTheDocument()
  expect(screen.getByText('You can resend in 14:00')).toBeInTheDocument()
  expectUnavailable(resendButton())

  secondsPass(839)
  expect(await screen.findByText('You can resend in 0:01', {}, { timeout: 2500 })).toBeInTheDocument()
  secondsPass(1)
  await waitFor(() => expectAvailable(resendButton()), { timeout: 2500 })
})

test('a refused first request says how long to wait', async () => {
  const api = signedOutWithRegistration()
  api.fail('POST', '/auth/register', { status: 429, detail: TOO_MANY, headers: { 'Retry-After': '45' } })
  const { user } = renderApp('/signup')
  await user.type(await screen.findByLabelText('Full name'), SARA.full_name)
  await user.type(screen.getByLabelText('Work email'), SARA.email)
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Too many requests for now. You can try again in 45 seconds.',
  )
  expect(screen.getByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
})

test('Use a different email returns to the form, keeping the name, and can ask again', async () => {
  const api = signedOutWithRegistration()
  const { user } = await askForLink(api)

  await user.click(screen.getByRole('button', { name: 'Use a different email' }))

  expect(await screen.findByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
  expect(screen.getByLabelText('Full name')).toHaveValue(SARA.full_name)
  expect(screen.getByLabelText('Work email')).toHaveValue('')
  expect(screen.getByLabelText('Work email')).toHaveFocus()

  await user.type(screen.getByLabelText('Work email'), 'sara.s@example.com')
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))

  await screen.findByRole('heading', { name: 'Check your email' })
  expect(screen.getByText('sara.s@example.com')).toBeInTheDocument()
  expect(api.callsTo('POST', '/auth/register').map((call) => call.body)).toEqual([
    SARA,
    { ...SARA, email: 'sara.s@example.com' },
  ])
})

// --- Finishing from the emailed link ------------------------------------------------------

test('the password page shows its requirements and validates before sending', async () => {
  const api = signedOutWithRegistration()
  const token = api.issueLink('sara@example.com', 'Sara Supervisor')
  const { user } = renderApp(`/register/complete#${token}`)

  const requirements = await screen.findByRole('list', { name: 'Password requirements' })
  expect(within(requirements).getByText('At least 12 characters')).toBeInTheDocument()
  expect(within(requirements).getByText('Both passwords match')).toBeInTheDocument()

  await user.type(screen.getByLabelText('Password'), 'too-short')
  await user.type(screen.getByLabelText('Confirm password'), 'too-short')
  await user.click(screen.getByRole('button', { name: 'Create account' }))
  expect(screen.getByText('Use at least 12 characters.')).toBeInTheDocument()

  await user.clear(screen.getByLabelText('Password'))
  await user.type(screen.getByLabelText('Password'), NEW_PASSWORD)
  await user.clear(screen.getByLabelText('Confirm password'))
  await user.type(screen.getByLabelText('Confirm password'), `${NEW_PASSWORD}!`)
  await user.click(screen.getByRole('button', { name: 'Create account' }))
  expect(screen.getByText('The passwords do not match.')).toBeInTheDocument()

  expect(api.callsTo('POST', '/auth/register/complete')).toHaveLength(0)
})

test('passwords can be shown and hidden', async () => {
  const api = signedOutWithRegistration()
  const { user } = renderApp(`/register/complete#${api.issueLink('sara@example.com', 'Sara')}`)
  const field = await screen.findByLabelText('Password')
  expect(field).toHaveAttribute('type', 'password')

  await user.click(screen.getByRole('button', { name: 'Show password' }))
  expect(field).toHaveAttribute('type', 'text')

  await user.click(screen.getByRole('button', { name: 'Hide password' }))
  expect(field).toHaveAttribute('type', 'password')
})

test('finishing registration leads to Sign in, where the new account works', async () => {
  const api = signedOutWithRegistration()
  const token = api.issueLink('sara@example.com', 'Sara Supervisor')
  const { user } = renderApp(`/register/complete#${token}`)

  await user.type(await screen.findByLabelText('Password'), NEW_PASSWORD)
  await user.type(screen.getByLabelText('Confirm password'), NEW_PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Create account' }))

  expect(await screen.findByText('Your account is ready. Sign in with your new password.')).toBeInTheDocument()
  expect(location()).toBe('/login')
  expect(api.callsTo('POST', '/auth/register/complete').map((call) => call.body)).toEqual([
    { token, password: NEW_PASSWORD },
  ])
  expect(api.callsTo('POST', '/auth/login')).toHaveLength(0) // not signed in automatically

  await user.type(screen.getByLabelText('Work email'), 'sara@example.com')
  await user.type(screen.getByLabelText('Password'), NEW_PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  const banner = await screen.findByRole('banner')
  expect(await within(banner).findByText('Sara Supervisor')).toBeInTheDocument()
})

test('a wrong password for a registered account is refused like any other', async () => {
  const api = signedOutWithRegistration()
  api.state.registered.push({
    employee: { id: '44444444-4444-4444-8444-444444444444', full_name: 'Sara', email: 'sara@example.com', role: 'employee' },
    password: NEW_PASSWORD,
  })
  const { user } = renderApp('/login')

  await user.type(await screen.findByLabelText('Work email'), 'sara@example.com')
  await user.type(screen.getByLabelText('Password'), 'not-the-password')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password.')
})

test('a tampered or unknown link gets the generic answer and a way to start again', async () => {
  signedOutWithRegistration()
  const { user } = renderApp('/register/complete#not-a-valid-token')

  await user.type(await screen.findByLabelText('Password'), NEW_PASSWORD)
  await user.type(screen.getByLabelText('Confirm password'), NEW_PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Create account' }))

  expect(await screen.findByRole('heading', { name: 'This link can’t be used' })).toBeInTheDocument()
  expect(screen.getByText(LINK_INVALID)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'request a new link' })).toHaveAttribute('href', '/signup')
})

test('an expired link says so and offers a new one', async () => {
  const api = signedOutWithRegistration()
  const token = api.issueLink('sara@example.com', 'Sara Supervisor', { expired: true })
  const { user } = renderApp(`/register/complete#${token}`)

  await user.type(await screen.findByLabelText('Password'), NEW_PASSWORD)
  await user.type(screen.getByLabelText('Confirm password'), NEW_PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Create account' }))

  expect(await screen.findByRole('heading', { name: 'This link has expired' })).toBeInTheDocument()
  expect(screen.queryByText(LINK_INVALID)).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Request a new link' })).toHaveAttribute('href', '/signup')
  expect(api.state.registered).toHaveLength(0)
})

test('a used link gets the generic answer, not "expired"', async () => {
  const api = signedOutWithRegistration()
  const token = api.issueLink('sara@example.com', 'Sara Supervisor')
  const first = renderApp(`/register/complete#${token}`)
  await first.user.type(await screen.findByLabelText('Password'), NEW_PASSWORD)
  await first.user.type(screen.getByLabelText('Confirm password'), NEW_PASSWORD)
  await first.user.click(screen.getByRole('button', { name: 'Create account' }))
  await waitFor(() => expect(location()).toBe('/login'))
  first.unmount()

  const again = renderApp(`/register/complete#${token}`)
  await again.user.type(await screen.findByLabelText('Password'), NEW_PASSWORD)
  await again.user.type(screen.getByLabelText('Confirm password'), NEW_PASSWORD)
  await again.user.click(screen.getByRole('button', { name: 'Create account' }))

  expect(await screen.findByRole('heading', { name: 'This link can’t be used' })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'This link has expired' })).not.toBeInTheDocument()
  expect(api.state.registered).toHaveLength(1)
})

test('opening the page without a link says so', async () => {
  signedOutWithRegistration()
  renderApp('/register/complete')

  expect(await screen.findByRole('heading', { name: 'Link not found' })).toBeInTheDocument()
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
})

test('existing seeded employees still sign in as before', async () => {
  signedOutWithRegistration()
  const { user } = renderApp('/login')

  await user.type(await screen.findByLabelText('Work email'), 'layla@example.com')
  await user.type(screen.getByLabelText('Password'), PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expect(await within(await screen.findByRole('banner')).findByText('Layla Test')).toBeInTheDocument()
})
