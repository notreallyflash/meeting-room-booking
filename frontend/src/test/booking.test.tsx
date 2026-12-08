import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { at, createFakeApi, HQ_ROOM, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

function withTwoBookings(api: FakeApi) {
  api.addBooking({ title: 'Budget review', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '11:00'), mine: false })
  api.addBooking({
    title: 'Team sync',
    description: 'Bring the roadmap',
    start_at: at(TODAY, '13:00'),
    end_at: at(TODAY, '14:00'),
  })
}

async function openNewBooking(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = await screen.findByRole('dialog', { name: 'Book HQ Meeting Room' })
  await waitFor(() => expect(within(dialog).getByLabelText('Start')).toBeEnabled())
  return within(dialog)
}

function optionTexts(select: HTMLElement): string[] {
  return within(select)
    .getAllByRole('option')
    .map((option) => option.textContent ?? '')
}

// --- Creating a booking --------------------------------------------------------------

test('a booking can be made in a few steps and appears on the schedule', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '12:30 (1 h 30 min)')
  await user.type(dialog.getByLabelText(/Description/), 'Mock-ups for the new portal')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:30.')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  const block = await screen.findByRole('button', { name: 'Design review, 11:00 to 12:30, your booking. Show details' })
  expect(block).toHaveTextContent('11:00 – 12:30')
  expect(block).toHaveTextContent('Yours')
  // It is drawn in the room's column, and the slots it covers can no longer be booked.
  expect(within(screen.getByRole('group', { name: 'HQ Meeting Room' })).getByRole('button', { name: /^Design review/ })).toBe(block)
  expect(screen.queryByRole('button', { name: 'Book HQ Meeting Room from 11:00, Sunday 6 December 2026' })).not.toBeInTheDocument()
})

test('the request carries offset-aware times and never an employee', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.type(dialog.getByLabelText('Title'), '  Design review  ')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '12:00 (1 h)')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await screen.findByRole('status')

  const [request] = api.callsTo('POST', '/bookings')
  expect(request.body).toEqual({
    title: 'Design review',
    description: null,
    start_at: '2026-12-06T08:00:00.000Z', // 11:00 in Kuwait
    end_at: '2026-12-06T09:00:00.000Z',
    room_id: HQ_ROOM.id, // always sent; never attendee_count for HQ, whose capacity is unknown
  })
  const sent = request.body as Record<string, string>
  expect(sent.start_at).toMatch(/(Z|[+-]\d{2}:\d{2})$/)
  expect(Object.keys(sent)).not.toContain('employee_id')
})

test('the form has no way to choose who the booking is for', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  const labels = dialog.getAllByRole('textbox').map((field) => field.getAttribute('name'))

  expect(labels).toEqual(['title', 'description'])
  expect(dialog.getAllByRole('combobox').map((field) => field.getAttribute('name'))).toEqual(['start', 'end'])
  expect(dialog.queryByLabelText(/employee|booked by|for whom/i)).not.toBeInTheDocument()
})

test('the dialog opens on the next free slot with a one-hour default', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  expect(dialog.getByLabelText('Date')).toHaveValue(TODAY)
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('09:00')
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('10:00 (1 h)')
})

test('clicking a free slot opens the dialog on that time', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: 'Book HQ Meeting Room from 15:30, Sunday 6 December 2026' }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Book HQ Meeting Room' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('15:30'))
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('16:30 (1 h)')
})

test('on a phone, clicking an available time opens the dialog at that time', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(max-width: 639px)',
    media: query,
    onchange: null,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    dispatchEvent: () => false,
  }))
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')

  const times = within(await screen.findByRole('list', { name: 'Available times' }))
  await user.click(times.getByRole('button', { name: 'Book HQ Meeting Room from 14:00' }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Book HQ Meeting Room' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('14:00'))
})

// --- Invalid selections cannot be made -------------------------------------------------

test('start times exclude the past and anything already booked', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  const starts = optionTexts(dialog.getByLabelText('Start'))

  expect(starts.slice(0, 4)).toEqual(['09:00', '09:30', '11:00', '11:30'])
  expect(starts).not.toContain('08:30') // past
  expect(starts).not.toContain('10:00') // booked
  expect(starts).not.toContain('13:00')
  expect(starts).not.toContain('18:00') // nothing can start at closing time
  expect(starts[starts.length - 1]).toBe('17:30')
})

test('end times come after the start and stop at the next booking', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.selectOptions(dialog.getByLabelText('Start'), '11:30')

  expect(optionTexts(dialog.getByLabelText('End'))).toEqual([
    '12:00 (30 min)',
    '12:30 (1 h)',
    '13:00 (1 h 30 min)',
  ])
})

test('changing the start keeps the end valid', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  await user.selectOptions(dialog.getByLabelText('End'), '17:00 (3 h)')

  await user.selectOptions(dialog.getByLabelText('Start'), '09:30')

  expect(dialog.getByLabelText('End')).toHaveDisplayValue('10:00 (30 min)')
})

test('changing the date loads that day’s free times', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  api.addBooking({ title: 'Workshop', start_at: at('2026-12-07', '08:00'), end_at: at('2026-12-07', '12:00'), mine: false })
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.clear(dialog.getByLabelText('Date'))
  await user.type(dialog.getByLabelText('Date'), '2026-12-07')

  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('12:00'))
  expect(dialog.getByText('Monday 7 December 2026')).toBeInTheDocument()
  expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('09:00')
})

test('a past date cannot be booked from the dialog', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  expect(dialog.getByLabelText('Date')).toHaveAttribute('min', TODAY)

  await user.clear(dialog.getByLabelText('Date'))
  await user.type(dialog.getByLabelText('Date'), '2026-12-01')

  expect(await dialog.findByText(/This date has passed/)).toBeInTheDocument()
  expect(dialog.queryByLabelText('Start')).not.toBeInTheDocument()
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)
})

test('a fully booked date offers no times', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'All day', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '18:00'), mine: false })
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Book HQ Meeting Room' }))

  expect(await dialog.findByText('No time is available on this date.')).toBeInTheDocument()
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
})

test('a missing title is reported and nothing is sent', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(dialog.getByText('Enter a title for the booking.')).toBeInTheDocument()
  expect(dialog.getByLabelText('Title')).toBeInvalid()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  await user.type(dialog.getByLabelText('Title'), '   ')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(dialog.getByText('Enter a title for the booking.')).toBeInTheDocument()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)
})

test('title and description lengths are limited to what the server accepts', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  expect(dialog.getByLabelText('Title')).toHaveAttribute('maxlength', '200')
  expect(dialog.getByLabelText(/Description/)).toHaveAttribute('maxlength', '2000')
})

// --- Server responses ------------------------------------------------------------------

test('a conflict shows a friendly message, keeps the form and refreshes the times', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  // Someone else takes 11:00-12:00 after the dialog was opened.
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), mine: false })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent(
    'That time has just been booked by someone else.',
  )
  expect(dialog.getByLabelText('Title')).toHaveValue('Design review') // nothing typed is lost
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('11:00'))
  expect(await screen.findByRole('button', { name: /Client call/, hidden: true })).toBeInTheDocument()

  // Choosing another time then succeeds.
  await user.selectOptions(dialog.getByLabelText('Start'), '12:00')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 12:00 – 13:00.')
})

test('a rule the server rejects is shown in the server’s own words', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  api.fail('POST', '/bookings', { status: 422, detail: 'A booking can be at most 120 minutes long.' })

  await user.type(dialog.getByLabelText('Title'), 'Long workshop')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('A booking can be at most 120 minutes long.')
  expect(screen.getByRole('dialog', { name: 'Book HQ Meeting Room' })).toBeInTheDocument()
})

test('a network failure keeps the dialog open so the booking can be retried', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  api.fail('POST', '/bookings', 'network')

  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('alert')).toHaveTextContent('Could not reach the server')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
  expect(api.state.bookings).toHaveLength(1)
})

test('submitting twice while the booking is being saved creates one booking', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  const saving = await dialog.findByRole('button', { name: 'Booking…' })
  expect(saving).toBeDisabled()
  await user.click(saving)
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  release()

  await screen.findByRole('status')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
  expect(api.state.bookings).toHaveLength(1)
})

test('closing the new-booking dialog books nothing', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Never mind')

  await user.click(dialog.getByRole('button', { name: 'Close' }))

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)
})

// --- Booking details and cancelling from the schedule --------------------------------------

test('details of someone else’s booking show the public facts and no way to cancel', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: /Budget review/ }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Budget review' }))
  expect(dialog.getByText('Sunday 6 December 2026')).toBeInTheDocument()
  expect(dialog.getByText(/10:00 – 11:00/)).toBeInTheDocument()
  expect(dialog.getByText('Omar Test')).toBeInTheDocument()
  expect(dialog.getByText('Confirmed')).toBeInTheDocument()
  expect(dialog.queryByText('Description')).not.toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Cancel booking' })).not.toBeInTheDocument()
  // The owner-only endpoint is not even asked.
  expect(api.calls.filter((call) => call.path.startsWith('/bookings/0'))).toHaveLength(0)
})

test('details of your own booking include the description and a cancel action', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: /Team sync/ }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  expect(await dialog.findByText('Bring the roadmap')).toBeInTheDocument()
  expect(dialog.getByText(/13:00 – 14:00/)).toBeInTheDocument()
  expect(dialog.getByText('(you)')).toBeInTheDocument()
  expect(dialog.getByRole('button', { name: 'Cancel booking' })).toBeInTheDocument()
})

test('cancelling asks for confirmation first, and can be backed out of', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  expect(dialog.getByText('Cancel this booking?')).toBeInTheDocument()
  expect(api.calls.filter((call) => call.method === 'DELETE')).toHaveLength(0)

  await user.click(dialog.getByRole('button', { name: 'Keep booking' }))

  expect(dialog.queryByText('Cancel this booking?')).not.toBeInTheDocument()
  expect(api.calls.filter((call) => call.method === 'DELETE')).toHaveLength(0)
  expect(api.state.bookings[1].status).toBe('confirmed')
})

test('confirming the cancellation frees the time on the schedule', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Cancelled: Team sync, Sun 6 Dec 2026, 13:00 – 14:00.')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await waitFor(() => expect(screen.queryByRole('button', { name: /Team sync/ })).not.toBeInTheDocument())
  expect(await screen.findByRole('button', { name: 'Book HQ Meeting Room from 13:00, Sunday 6 December 2026' })).toBeInTheDocument()
  expect(api.state.bookings[1].status).toBe('cancelled') // kept, not deleted
})

test('a failed cancellation is reported and the booking stays', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  api.fail('DELETE', `/bookings/${api.state.bookings[1].id}`, 'network')

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('Could not reach the server')
  expect(api.state.bookings[1].status).toBe('confirmed')
})

test('a booking that has already ended cannot be cancelled', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Morning stand-up', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30') })
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: /Morning stand-up/ }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Morning stand-up' }))
  expect(await dialog.findByText('Ended')).toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Cancel booking' })).not.toBeInTheDocument()
})

test('the new-booking dialog opens with the cursor in the title field', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  expect(dialog.getByLabelText('Title')).toHaveFocus()
})

test('the title field says that everyone can see it; the description says only you can', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  expect(dialog.getByLabelText('Title')).toHaveAccessibleDescription('Everyone can see the title on the schedule.')
  expect(dialog.getByLabelText(/Description/)).toHaveAccessibleDescription('Only you can see the description.')
})
