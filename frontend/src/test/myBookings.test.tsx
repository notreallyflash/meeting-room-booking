import { screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { at, createFakeApi, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** Two upcoming, one finished, one cancelled, and one that belongs to someone else. */
function withHistory(api: FakeApi) {
  api.addBooking({ title: 'Design review', start_at: at('2026-12-08', '14:00'), end_at: at('2026-12-08', '15:00') })
  api.addBooking({
    title: 'Team sync',
    description: 'Bring the roadmap',
    start_at: at(TODAY, '13:00'),
    end_at: at(TODAY, '14:00'),
  })
  api.addBooking({ title: 'Kick-off', start_at: at('2026-12-01', '10:00'), end_at: at('2026-12-01', '11:00') })
  api.addBooking({
    title: 'Dropped idea',
    start_at: at('2026-12-09', '10:00'),
    end_at: at('2026-12-09', '11:00'),
    status: 'cancelled',
  })
  api.addBooking({ title: 'Omar’s meeting', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), mine: false })
}

function rowTitles(): string[] {
  return within(screen.getByRole('main'))
    .getAllByRole('listitem')
    .map((row) => row.textContent ?? '')
}

test('upcoming bookings are listed soonest first, with date and time', async () => {
  const api = createFakeApi()
  withHistory(api)
  renderApp('/bookings')

  const first = await screen.findByRole('button', { name: /Team sync/ })

  expect(first).toHaveTextContent('Sun 6 Dec 2026')
  expect(first).toHaveTextContent('13:00 – 14:00')
  expect(first).toHaveTextContent('Confirmed')
  const rows = rowTitles()
  expect(rows).toHaveLength(2)
  expect(rows[0]).toContain('Team sync')
  expect(rows[1]).toContain('Design review')
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(1)
  expect(screen.getByRole('button', { name: 'Upcoming' })).toHaveAttribute('aria-pressed', 'true')
})

test('only the employee’s own bookings appear', async () => {
  const api = createFakeApi()
  withHistory(api)
  renderApp('/bookings')

  await screen.findByRole('button', { name: /Team sync/ })

  expect(screen.queryByText(/Omar’s meeting/)).not.toBeInTheDocument()
})

test('the past tab shows finished and cancelled bookings with their status', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings')
  await screen.findByRole('button', { name: /Team sync/ })

  await user.click(screen.getByRole('button', { name: 'Past & cancelled' }))

  const cancelled = await screen.findByRole('button', { name: /Dropped idea/ })
  expect(cancelled).toHaveTextContent('Cancelled')
  expect(screen.getByRole('button', { name: /Kick-off/ })).toHaveTextContent('Ended')
  expect(screen.queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument()
  expect(screen.getByTestId('location')).toHaveTextContent('/bookings?scope=past')
  expect(screen.getByRole('button', { name: 'Past & cancelled' })).toHaveAttribute('aria-pressed', 'true')
})

test('the past tab can be opened directly from its address', async () => {
  const api = createFakeApi()
  withHistory(api)
  renderApp('/bookings?scope=past')

  expect(await screen.findByRole('button', { name: /Kick-off/ })).toBeInTheDocument()
})

test('an empty list explains itself and points to the schedule', async () => {
  createFakeApi()
  const { user } = renderApp('/bookings')

  expect(await screen.findByText('You have no upcoming bookings.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'room schedule' })).toHaveAttribute('href', '/')

  await user.click(screen.getByRole('button', { name: 'Past & cancelled' }))
  expect(await screen.findByText('You have no past bookings.')).toBeInTheDocument()
})

test('a failed load shows an error with a retry that works', async () => {
  const api = createFakeApi()
  withHistory(api)
  api.fail('GET', '/bookings/mine', { status: 500 })
  const { user } = renderApp('/bookings')

  expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong on the server')

  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('button', { name: /Team sync/ })).toBeInTheDocument()
})

test('opening a booking shows its full details', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings')

  await user.click(await screen.findByRole('button', { name: /Team sync/ }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  expect(dialog.getByText('Sunday 6 December 2026')).toBeInTheDocument()
  expect(dialog.getByText(/13:00 – 14:00/)).toBeInTheDocument()
  expect(dialog.getByText('Layla Test')).toBeInTheDocument()
  expect(dialog.getByText('Bring the roadmap')).toBeInTheDocument()
  expect(dialog.getByText('Confirmed')).toBeInTheDocument()
})

test('an upcoming booking can be cancelled and moves to the past list', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Cancelled: Team sync, Sun 6 Dec 2026, 13:00 – 14:00.')
  await waitFor(() => expect(screen.queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument())
  expect(screen.getByRole('button', { name: /Design review/ })).toBeInTheDocument()
  expect(api.calls.filter((call) => call.method === 'DELETE')).toHaveLength(1)

  await user.click(screen.getByRole('button', { name: 'Past & cancelled' }))
  expect(await screen.findByRole('button', { name: /Team sync/ })).toHaveTextContent('Cancelled')
})

test('cancelling the last upcoming booking leaves the empty state with a way to book', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

  expect(await screen.findByText('You have no upcoming bookings.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Upcoming' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByRole('link', { name: 'room schedule' })).toHaveAttribute('href', '/')
  expect(api.calls.filter((call) => call.method === 'DELETE')).toHaveLength(1)
})

test('past and cancelled bookings offer no cancel action', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings?scope=past')

  await user.click(await screen.findByRole('button', { name: /Kick-off/ }))
  let dialog = within(await screen.findByRole('dialog', { name: 'Kick-off' }))
  expect(dialog.getByText('Ended')).toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Cancel booking' })).not.toBeInTheDocument()
  await user.click(dialog.getByRole('button', { name: 'Close' }))

  await user.click(screen.getByRole('button', { name: /Dropped idea/ }))
  dialog = within(await screen.findByRole('dialog', { name: 'Dropped idea' }))
  expect(dialog.getByText('Cancelled')).toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Cancel booking' })).not.toBeInTheDocument()
})

test('a booking made on the schedule shows up under My Bookings', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: 'Book Classroom from 11:00, Sunday 6 December 2026' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00'))
  await user.type(dialog.getByLabelText('Title'), 'Planning')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await screen.findByRole('status')

  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'My Bookings' }))

  const row = await screen.findByRole('button', { name: /Planning/ })
  expect(row).toHaveTextContent('11:00 – 12:00')
})

test('the session expiring on this page returns to login', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings')
  await screen.findByRole('button', { name: /Team sync/ })
  api.expireSession()

  await user.click(screen.getByRole('button', { name: 'Past & cancelled' }))

  expect(await screen.findByLabelText('Work email')).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('Your session has ended')
})

// --- Grouping, confirmation and notifications (V1 polish) ---------------------------------

test('bookings are grouped under date headings', async () => {
  const api = createFakeApi()
  withHistory(api)
  renderApp('/bookings')
  await screen.findByRole('button', { name: /Team sync/ })

  const today = screen.getByRole('region', { name: /Sunday 6 December 2026/ })
  expect(within(today).getByText('Today')).toBeInTheDocument()
  expect(within(today).getByRole('button', { name: /Team sync/ })).toBeInTheDocument()
  const later = screen.getByRole('region', { name: /Tuesday 8 December 2026/ })
  expect(within(later).getByRole('button', { name: /Design review/ })).toBeInTheDocument()
  expect(within(later).queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument()
})

test('a booking tomorrow is grouped under its date, marked "Tomorrow"', async () => {
  // The schedule's former "Your next booking" panel said Today/Tomorrow; My Bookings carries it now.
  const api = createFakeApi()
  api.addBooking({ title: 'Kick-off', start_at: at('2026-12-07', '10:00'), end_at: at('2026-12-07', '11:00') })
  renderApp('/bookings')
  await screen.findByRole('button', { name: /Kick-off/ })

  const tomorrow = screen.getByRole('region', { name: /Monday 7 December 2026/ })
  expect(within(tomorrow).getByText('Tomorrow')).toBeInTheDocument()
  expect(within(tomorrow).getByRole('button', { name: /Kick-off/ })).toHaveTextContent('10:00 – 11:00')
})

test('cancelling a booking that has started says only the rest of it becomes free', async () => {
  // It is 09:00: the booking began at 08:30.
  const api = createFakeApi()
  api.addBooking({ title: 'Morning review', start_at: at(TODAY, '08:30'), end_at: at(TODAY, '10:00') })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Morning review/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Morning review' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  const confirm = within(dialog.getByRole('group', { name: 'Cancel this booking?' }))
  expect(
    confirm.getByText('The rest of this booking, until 10:00, will become free for others to book. This cannot be undone.'),
  ).toBeInTheDocument()
  expect(confirm.queryByText(/08:30 – 10:00 will become free/)).not.toBeInTheDocument()
})

test('cancelling a booking in progress that ends at midnight says it frees the time until midnight tonight', async () => {
  // It is 09:00: the booking runs from 08:00 to the end of the day.
  const api = createFakeApi()
  api.addBooking({ title: 'All-day offsite', start_at: at(TODAY, '08:00'), end_at: at('2026-12-07', '00:00') })
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /All-day offsite/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'All-day offsite' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  const confirm = within(dialog.getByRole('group', { name: 'Cancel this booking?' }))
  expect(
    confirm.getByText(
      'The rest of this booking, until midnight tonight, will become free for others to book. This cannot be undone.',
    ),
  ).toBeInTheDocument()
  // Neither "00:00" (reads as already over) nor "the next day" (it is the same day's close).
  expect(confirm.queryByText(/00:00|next day/)).not.toBeInTheDocument()
})

test('cancelling is a separate, labelled confirmation step, and the result can be dismissed', async () => {
  const api = createFakeApi()
  withHistory(api)
  const { user } = renderApp('/bookings')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  const confirm = within(dialog.getByRole('group', { name: 'Cancel this booking?' }))
  expect(confirm.getByText(/13:00 – 14:00 will become free/)).toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument() // one decision at a time
  await user.click(confirm.getByRole('button', { name: 'Yes, cancel booking' }))

  const toast = await screen.findByRole('status')
  expect(toast).toHaveTextContent('Cancelled: Team sync, Sun 6 Dec 2026, 13:00 – 14:00.')
  await user.click(within(toast).getByRole('button', { name: 'Dismiss' }))
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})

test('a booking happening now is marked In progress, and the page links back to the schedule', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Early stand-up', start_at: at(TODAY, '08:30'), end_at: at(TODAY, '09:30') }) // now is 09:00
  renderApp('/bookings')

  const row = await screen.findByRole('button', { name: /Early stand-up/ })
  expect(row).toHaveTextContent('In progress')
  expect(row).not.toHaveTextContent('Confirmed')
  expect(screen.getByRole('link', { name: 'Go to schedule' })).toHaveAttribute('href', '/')
})
