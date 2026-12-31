import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { dropDraft, hasHeldDraft, HELD_DRAFT_MAX_AGE_MS, peekDraft } from '../components/meeting/heldDraft'
import { at, createFakeApi, LAYLA, NOW, OMAR, PASSWORD, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/**
 * What happens to notes when saving is not possible: the session ends, the network or
 * the server goes away, the tab is hidden. Nothing here is ever written to browser
 * storage; a draft kept across a sign-in lives in the page's memory only.
 */

const LONG = { timeout: 5_000 }
const DRAFT = 'Typed just as the session ended'

afterEach(() => {
  dropDraft()
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' })
})

function meeting(api: FakeApi) {
  return api.addBooking({ title: 'Quarterly planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
}

function page(bookingId: string) {
  return `/bookings/${bookingId}/meeting`
}

function location(): string {
  return screen.getByTestId('location').textContent ?? ''
}

function notesField(): HTMLTextAreaElement {
  return within(screen.getByRole('region', { name: 'Notes' })).getByRole('textbox') as HTMLTextAreaElement
}

function notesPuts(api: FakeApi, bookingId: string) {
  return api.callsTo('PUT', `/bookings/${bookingId}/workspace/notes`)
}

async function signIn(user: UserEvent, email: string) {
  await user.type(await screen.findByLabelText('Work email'), email)
  await user.type(screen.getByLabelText('Password'), PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

/** Type, then lose the session: the save is answered 401 and the app goes to sign-in. */
async function expireWhileTyping(api: FakeApi, text = DRAFT) {
  api.expireSession()
  fireEvent.change(notesField(), { target: { value: text } })
  fireEvent.blur(notesField())
  await waitFor(() => expect(location()).toMatch(/^\/login/), LONG)
}

function nothingInBrowserStorage() {
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0)
}

// --- The session ends ---------------------------------------------------------------------

test('notes unsaved when the session ends are kept in memory, not shown, and put back for the same employee', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })

  await expireWhileTyping(api)

  // The sign-in screen says what is happening and shows none of the text.
  expect(await screen.findByText(/Your session has ended/)).toHaveTextContent(
    'The meeting notes you had not saved yet are kept while this page stays open',
  )
  expect(screen.queryByText(DRAFT)).not.toBeInTheDocument()
  expect(document.body.textContent).not.toContain(DRAFT)
  expect(api.state.workspaces[booking.id]).toBeUndefined() // nothing was saved
  nothingInBrowserStorage()

  await signIn(user, LAYLA.email)

  // Back on the same workspace, with the text in the field and on its way to the server.
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })
  expect(location()).toBe(page(booking.id))
  expect(notesField()).toHaveValue(DRAFT)
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe(DRAFT), LONG)
  await waitFor(() => expect(within(screen.getByRole('region', { name: 'Notes' })).getByText(/^Saved at/)).toBeInTheDocument())
  expect(screen.queryByText(/notes you had not saved when your session ended/)).not.toBeInTheDocument()
  expect(hasHeldDraft()).toBe(false)
  nothingInBrowserStorage()
})

test('restored notes say they are not saved yet until the server has them', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })
  await expireWhileTyping(api)
  api.fail('PUT', `/bookings/${booking.id}/workspace/notes`, 'network', 'always')

  await signIn(user, LAYLA.email)

  const notes = await screen.findByRole('region', { name: 'Notes' })
  expect(await within(notes).findByText(/notes you had not saved when your session ended/)).toBeInTheDocument()
  expect(await within(notes).findByText('Not saved')).toBeInTheDocument()
  expect(within(notes).queryByText(/^Saved at/)).not.toBeInTheDocument()
  expect(notesField()).toHaveValue(DRAFT)

  api.recover('PUT', `/bookings/${booking.id}/workspace/notes`)
  await user.click(within(notes).getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe(DRAFT))
})

test('a different employee signing in never receives the kept notes', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })
  await expireWhileTyping(api)
  expect(hasHeldDraft()).toBe(true)

  await signIn(user, OMAR.email)

  await screen.findByRole('heading', { name: 'This meeting workspace isn’t available' })
  expect(hasHeldDraft()).toBe(false)
  expect(document.body.textContent).not.toContain(DRAFT)
  expect(notesPuts(api, booking.id).filter((call) => (call.body as { notes: string }).notes === DRAFT)).toHaveLength(1) // the refused one only
})

test('kept notes are never saved over notes that changed meanwhile: it becomes a choice', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  Object.assign(api.workspace(booking.id), { notes: 'Original', version: 1 })
  const { user } = renderApp(page(booking.id))
  await waitFor(() => expect(notesField()).toHaveValue('Original'))
  await expireWhileTyping(api, 'Original plus mine')
  // Saved from another device while this one was signed out.
  Object.assign(api.workspace(booking.id), { notes: 'From my phone', version: 2 })

  await signIn(user, LAYLA.email)

  const notes = await screen.findByRole('region', { name: 'Notes' })
  expect(await within(notes).findByText(/changed in another tab or on another device/, {}, LONG)).toBeInTheDocument()
  expect(notesField()).toHaveValue('Original plus mine')
  expect(api.state.workspaces[booking.id].notes).toBe('From my phone')
})

test('kept notes are for one booking, and are forgotten after an hour', () => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(NOW))
  createFakeApi()
  // Through the module directly: the hour cannot be waited for in a page test.
  return import('../components/meeting/heldDraft').then(({ holdDraft }) => {
    holdDraft({ employeeId: LAYLA.id, bookingId: 'a', text: 'x', baseVersion: 0 })
    expect(peekDraft(LAYLA.id, 'b')).toBeNull()
    expect(peekDraft(OMAR.id, 'a')).toBeNull()
    expect(peekDraft(LAYLA.id, 'a')?.text).toBe('x')
    vi.setSystemTime(new Date(Date.parse(NOW) + HELD_DRAFT_MAX_AGE_MS + 1))
    expect(peekDraft(LAYLA.id, 'a')).toBeNull()
    expect(hasHeldDraft()).toBe(false)
  })
})

test('logging out, or choosing to leave without saving, keeps nothing', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  api.fail('PUT', `/bookings/${booking.id}/workspace/notes`, 'network', 'always')
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })

  fireEvent.change(notesField(), { target: { value: 'Discarded on purpose' } })
  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Room Schedule' }))
  const dialog = await screen.findByRole('dialog', { name: 'Your notes are not saved' })
  await user.click(within(dialog).getByRole('button', { name: 'Leave without saving' }))
  await waitFor(() => expect(location()).toBe('/'))
  expect(hasHeldDraft()).toBe(false)

  await user.click(screen.getByRole('button', { name: /Log out/ }))
  await screen.findByLabelText('Work email')
  expect(hasHeldDraft()).toBe(false)
  expect(screen.queryByText(/Your session has ended/)).not.toBeInTheDocument()
})

// --- The network or the server goes away -----------------------------------------------------

test('a server that is unavailable is reported as not saved, every time, until a save really works', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const url = `/bookings/${booking.id}/workspace/notes`
  api.fail('PUT', url, { status: 503 }, 'always')
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })
  const notes = screen.getByRole('region', { name: 'Notes' })

  await user.type(notesField(), 'Kept through every failure')
  await user.tab()
  await within(notes).findByRole('alert')

  for (let attempt = 0; attempt < 3; attempt += 1) {
    const before = notesPuts(api, booking.id).length
    await user.click(within(notes).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(notesPuts(api, booking.id).length).toBe(before + 1))
    await within(notes).findByRole('button', { name: 'Try again' })
    expect(within(notes).getByText('Not saved')).toBeInTheDocument()
    expect(within(notes).queryByText(/^Saved at/)).not.toBeInTheDocument()
    expect(notesField()).toHaveValue('Kept through every failure')
  }
  expect(api.state.workspaces[booking.id]).toBeUndefined()

  api.recover('PUT', url)
  await user.click(within(notes).getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('Kept through every failure'))
  expect(await within(notes).findByText(/^Saved at/)).toBeInTheDocument()
})

test('when the network comes back, notes that failed to save are sent again without being asked', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const url = `/bookings/${booking.id}/workspace/notes`
  api.fail('PUT', url, 'network', 'always')
  const { user } = renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })

  await user.type(notesField(), 'Written offline')
  await user.tab()
  await within(screen.getByRole('region', { name: 'Notes' })).findByRole('alert')

  api.recover('PUT', url)
  window.dispatchEvent(new Event('online'))

  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('Written offline'))
  await waitFor(() => expect(screen.queryByText(/Notes not saved/)).not.toBeInTheDocument())
})

// --- The tab is hidden, and typing without a pause ---------------------------------------------

test('hiding the tab saves at once, with a request allowed to outlive the page', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })

  fireEvent.change(notesField(), { target: { value: 'Typed, then the phone was locked' } })
  expect(notesPuts(api, booking.id)).toHaveLength(0)
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' })
  document.dispatchEvent(new Event('visibilitychange'))

  await waitFor(() => expect(notesPuts(api, booking.id)).toHaveLength(1), { timeout: 1_000 })
  const sent = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === 'PUT')
  expect(sent?.[1]?.keepalive).toBe(true)
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('Typed, then the phone was locked'))
})

test('typing without a pause is still saved once ten seconds have passed', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  renderApp(page(booking.id))
  await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })

  fireEvent.change(notesField(), { target: { value: 'a' } })
  // Ten seconds of unbroken typing later (the clock is the test's; see renderApp).
  vi.setSystemTime(new Date(Date.parse(NOW) + 10_000))
  fireEvent.change(notesField(), { target: { value: 'ab' } })

  // Well inside the usual wait for a pause (1.5 s): the save did not wait for one.
  await waitFor(() => expect(notesPuts(api, booking.id)).toHaveLength(1), { timeout: 1_000 })
  expect(notesPuts(api, booking.id)[0].body).toEqual({ notes: 'ab', base_version: 0 })
})
