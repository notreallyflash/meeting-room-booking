/**
 * After a failed submit the employee is taken to what went wrong (U6): the first invalid
 * field when the form's own checks fail, the error message when the server refuses.
 * Before this, focus stayed on the submit button and the error could go unnoticed, by a
 * screen reader user or on a phone where the message is above the visible part of a dialog.
 *
 * jsdom lays nothing out, so that the browser scrolls a focused element into view is
 * not checked here; that focus lands on the right element is.
 */
import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { at, createFakeApi, HUDDLE_ROOM, LAYLA, MEETING_ROOM, NOURA, PASSWORD, TODAY } from './fakeApi'
import { renderApp } from './renderApp'

async function openNewBooking(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = await screen.findByRole('dialog', { name: 'Book Classroom' })
  await waitFor(() => expect(within(dialog).getByLabelText('Start')).toBeEnabled())
  return within(dialog)
}

/** The field has focus, is marked invalid, and its error is what describes it. */
function expectFocusedWithError(field: HTMLElement, error: string) {
  expect(field).toHaveFocus()
  expect(field).toBeInvalid()
  expect(field).toHaveAccessibleDescription(error)
}

// --- Booking ---------------------------------------------------------------------------

test('booking without a title moves focus from the button to the Title field and its error', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expectFocusedWithError(dialog.getByLabelText('Title'), 'Enter a title for the booking.')
  // The error is read with the field it belongs to, not announced a second time by itself.
  expect(dialog.queryByRole('alert')).not.toBeInTheDocument()
})

test('with several problems, focus goes to the first one in the form', async () => {
  const api = createFakeApi()
  api.state.rooms.push({ ...MEETING_ROOM }) // holds 10: the form then asks how many attend
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.selectOptions(dialog.getByLabelText('Room'), MEETING_ROOM.id)
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeEnabled())

  await user.type(await dialog.findByLabelText(/Attendees/), '99')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expectFocusedWithError(dialog.getByLabelText('Title'), 'Enter a title for the booking.')
  expect(dialog.getByLabelText(/Attendees/)).toBeInvalid()

  // With the title fixed, the next submit lands on the field that is still wrong.
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expectFocusedWithError(dialog.getByLabelText(/Attendees/), 'Meeting Room holds at most 10 people.')
})

test('a booking conflict moves focus to its message, inside the dialog', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), mine: false })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  const alert = await dialog.findByRole('alert')
  expect(alert).toHaveTextContent('That time has just been booked by someone else.')
  await waitFor(() => expect(alert).toHaveFocus())
  expect(alert).toHaveAttribute('tabindex', '-1') // reachable by code, not a Tab stop
  expect(dialog.getAllByRole('alert')).toHaveLength(1) // said once
  // The form is still there to correct, and the next thing Tab reaches is its first field.
  await user.tab()
  expect(dialog.getByLabelText('Title')).toHaveFocus()
})

test('a second refusal takes focus to the message again', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  api.fail('POST', '/bookings', { status: 500 }, 'always')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await waitFor(() => expect(dialog.getByRole('alert')).toHaveFocus())
  await user.click(dialog.getByLabelText('Title'))
  expect(dialog.getByLabelText('Title')).toHaveFocus()

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await waitFor(() => expect(dialog.getByRole('alert')).toHaveFocus())
})

test('typing in a form never moves focus by itself', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.click(dialog.getByRole('button', { name: 'Book room' })) // Title is now invalid and focused

  await user.type(dialog.getByLabelText(/Description/), 'Notes')

  expect(dialog.getByLabelText(/Description/)).toHaveFocus()
  expect(dialog.getByLabelText(/Description/)).toHaveValue('Notes')
})

// --- Sign in ---------------------------------------------------------------------------

test('signing in with nothing filled in moves focus to the email field', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await user.click(await screen.findByRole('button', { name: 'Sign in' }))

  expectFocusedWithError(screen.getByLabelText('Work email'), 'Enter your work email.')
})

test('signing in without a password moves focus to the password field', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await user.type(await screen.findByLabelText('Work email'), LAYLA.email)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expectFocusedWithError(screen.getByLabelText('Password'), 'Enter your password.')
})

test('a rejected sign-in moves focus to the message', async () => {
  createFakeApi({ loggedIn: false })
  const { user } = renderApp('/login')
  await user.type(await screen.findByLabelText('Work email'), LAYLA.email)
  await user.type(screen.getByLabelText('Password'), 'wrong-password-123')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent('Incorrect email or password.')
  await waitFor(() => expect(alert).toHaveFocus())
  expect(PASSWORD).not.toBe('wrong-password-123')
})

// --- Registration ----------------------------------------------------------------------

test('asking for a link with an invalid email moves focus to that field', async () => {
  const api = createFakeApi({ loggedIn: false })
  api.state.registrationEnabled = true
  const { user } = renderApp('/signup')
  await user.type(await screen.findByLabelText('Full name'), 'Sara Supervisor')
  await user.type(screen.getByLabelText('Work email'), 'not-an-email')
  await user.click(screen.getByRole('button', { name: 'Send confirmation link' }))

  expectFocusedWithError(screen.getByLabelText('Work email'), 'Enter a valid email address.')
  expect(api.callsTo('POST', '/auth/register')).toHaveLength(0)
})

test('passwords that do not match move focus to the confirmation field', async () => {
  const api = createFakeApi({ loggedIn: false })
  api.state.registrationEnabled = true
  const { user } = renderApp(`/register/complete#${api.issueLink('sara@example.com', 'Sara Supervisor')}`)
  await user.type(await screen.findByLabelText('Password'), 'a-long-enough-password')
  await user.type(screen.getByLabelText('Confirm password'), 'a-different-password')
  await user.click(screen.getByRole('button', { name: 'Create account' }))

  expectFocusedWithError(screen.getByLabelText('Confirm password'), 'The passwords do not match.')
})

// --- Office Administrator ----------------------------------------------------------------

function asAdmin() {
  const api = createFakeApi()
  api.state.employee = NOURA
  api.state.rooms.push({ ...HUDDLE_ROOM })
  api.addBooking({ title: 'Layla planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  return api
}

test('creating a room with nothing filled in moves focus to Name; with a name, to Capacity', async () => {
  asAdmin()
  const { user } = renderApp('/admin?view=rooms')
  await user.click(await screen.findByRole('button', { name: 'New room' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'New room' }))

  await user.click(dialog.getByRole('button', { name: 'Create room' }))
  expectFocusedWithError(dialog.getByRole('textbox', { name: 'Name' }), 'Give the room a name.')

  await user.type(dialog.getByRole('textbox', { name: 'Name' }), 'Quiet Corner')
  await user.click(dialog.getByRole('button', { name: 'Create room' }))
  expectFocusedWithError(dialog.getByRole('textbox', { name: /Capacity/ }), 'A whole number from 1 to 500.')
})

test('cancelling on behalf without a reason moves focus to Reason; a refusal, to its message', async () => {
  const api = asAdmin()
  const id = api.state.bookings[0].id
  api.fail('POST', `/admin/bookings/${id}/cancel`, { status: 409, detail: 'This booking is already cancelled.' })
  const { user } = renderApp('/admin')
  await user.click(await screen.findByRole('button', { name: 'Cancel Layla planning' }))
  const dialog = within(await screen.findByRole('dialog'))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  expectFocusedWithError(dialog.getByRole('textbox', { name: 'Reason' }), 'Give a reason; the employee will see it.')

  await user.type(dialog.getByRole('textbox', { name: 'Reason' }), 'Clash')
  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  const alert = await dialog.findByRole('alert')
  expect(alert).toHaveTextContent('This booking is already cancelled.')
  await waitFor(() => expect(alert).toHaveFocus())
})
