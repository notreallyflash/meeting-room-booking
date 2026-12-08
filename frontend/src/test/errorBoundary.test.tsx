import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createElement } from 'react'
import { afterEach, describe, expect, onTestFinished, test, vi } from 'vitest'
import { AppErrorBoundary } from '../components/AppErrorBoundary'
import { reportRenderError } from '../lib/reportRenderError'
import { createFakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** Text that must never reach the screen: what an error message might carry. */
const SECRET = 'relation "auth_sessions" token=abc123 at SchedulePage.tsx:42'

// My Bookings, made to fail while rendering when a test asks it to.
const boom = vi.hoisted(() => ({ on: false }))
vi.mock('../pages/MyBookingsPage', async (importOriginal) => {
  const original = await importOriginal<typeof import('../pages/MyBookingsPage')>()
  return {
    MyBookingsPage: () => {
      if (boom.on) throw new Error(SECRET)
      return createElement(original.MyBookingsPage)
    },
  }
})

afterEach(() => {
  boom.on = false
  vi.unstubAllEnvs()
})

/** React reports every caught render error to the console; keep test output clean. */
function quietConsole() {
  const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
  onTestFinished(() => spy.mockRestore())
  return spy
}

function Broken(): never {
  throw new Error(SECRET)
}

describe('the recovery screen', () => {
  test('a render error is caught and replaced by the recovery screen, without its details', async () => {
    quietConsole()
    render(
      <AppErrorBoundary onReload={() => {}}>
        <Broken />
      </AppErrorBoundary>,
    )

    const heading = await screen.findByRole('heading', { level: 1, name: 'Something went wrong' })
    expect(heading).toHaveFocus()
    expect(screen.getByText('Atrium couldn’t show this page.')).toBeInTheDocument()
    expect(document.title).toBe('Something went wrong · Atrium')
    expect(document.body).not.toHaveTextContent(/token|auth_sessions|SchedulePage|abc123|Error/)
    expect(screen.getByRole('link', { name: 'Go to the room schedule' })).toHaveAttribute('href', '/')
  })

  test('Reload is a button that works with the keyboard', async () => {
    quietConsole()
    const reload = vi.fn()
    const user = userEvent.setup()
    render(
      <AppErrorBoundary onReload={reload}>
        <Broken />
      </AppErrorBoundary>,
    )
    await screen.findByRole('heading', { name: 'Something went wrong' })

    await user.tab() // from the heading to Reload, the first control
    expect(screen.getByRole('button', { name: 'Reload' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(reload).toHaveBeenCalledTimes(1)
  })

  test('children that render normally are shown unchanged', () => {
    render(
      <AppErrorBoundary>
        <p>Room Schedule</p>
      </AppErrorBoundary>,
    )
    expect(screen.getByText('Room Schedule')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Something went wrong' })).not.toBeInTheDocument()
  })
})

describe('in the app', () => {
  test('a page that fails to render shows the recovery screen in place of a blank page', async () => {
    quietConsole()
    createFakeApi()
    boom.on = true
    renderApp('/bookings')

    expect(await screen.findByRole('heading', { level: 1, name: 'Something went wrong' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/token|auth_sessions|abc123/)
  })

  test('every route renders normally when nothing fails', async () => {
    createFakeApi()
    renderApp('/bookings')
    expect(await screen.findByRole('heading', { level: 1, name: 'My Bookings' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Something went wrong' })).not.toBeInTheDocument()
  })

  test('an API error on the schedule stays an alert with Try again, not the recovery screen', async () => {
    const api = createFakeApi()
    api.fail('GET', '/availability', { status: 500 }, 'always')
    renderApp('/')

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Something went wrong' })).not.toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument()
  })

  test('an API error in My Bookings stays an alert with Try again, not the recovery screen', async () => {
    const api = createFakeApi()
    api.fail('GET', '/bookings/mine', 'network', 'always')
    renderApp('/bookings')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
    expect(screen.queryByRole('heading', { name: 'Something went wrong' })).not.toBeInTheDocument()
  })

  test('a rejected sign-in stays on the sign-in form', async () => {
    createFakeApi({ loggedIn: false })
    const { user } = renderApp('/login')
    await user.type(await screen.findByLabelText('Work email'), 'layla@example.com')
    await user.type(screen.getByLabelText('Password', { exact: true }), 'wrong password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('Incorrect email or password.')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Something went wrong' })).not.toBeInTheDocument()
  })
})

describe('console reporting', () => {
  test('in development the error and component stack are logged', () => {
    const spy = quietConsole()
    vi.stubEnv('DEV', true)
    const error = new Error(SECRET)
    reportRenderError(error, { componentStack: '\n    at Broken' })
    expect(spy).toHaveBeenCalledWith('Atrium: a screen failed to render.', error, '\n    at Broken')
  })

  test('in production one plain line is logged, with no message, stack or data', () => {
    const spy = quietConsole()
    vi.stubEnv('DEV', false)
    reportRenderError(new Error(SECRET), { componentStack: '\n    at Broken' })
    expect(spy).toHaveBeenCalledTimes(1)
    expect(spy).toHaveBeenCalledWith('Atrium: a screen failed to render.')
  })
})
