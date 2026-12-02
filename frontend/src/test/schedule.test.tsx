import { fireEvent, screen, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { at, createFakeApi, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** 10:00-11:00 by Omar, 13:00-14:00 by the signed-in employee. Office hours 08:00-18:00, now 09:00. */
function withTwoBookings(api: FakeApi) {
  api.addBooking({
    title: 'Budget review',
    start_at: at(TODAY, '10:00'),
    end_at: at(TODAY, '11:00'),
    mine: false,
    description: 'Confidential figures',
  })
  api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
}

function location() {
  return screen.getByTestId('location').textContent
}

async function scheduleLoaded() {
  await screen.findByRole('list', { name: 'Legend' })
  await screen.findByText('HQ Meeting Room')
}

// --- Availability rendering -------------------------------------------------------

test('shows the room, the date and the day at a glance', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  expect(await screen.findByText('HQ Meeting Room')).toBeInTheDocument()
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Sunday 6 December 2026')
  expect(screen.getByRole('button', { name: 'Today' })).toBeDisabled() // today is marked by the Today button
  expect(screen.getByRole('button', { name: /Book$/ })).toBeEnabled()
  expect(api.callsTo('GET', '/availability')).toHaveLength(1)
})

test('booked intervals show the title, time and who booked', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  const other = await screen.findByRole('button', { name: /Budget review/ })
  expect(other).toHaveTextContent('10:00 – 11:00')
  expect(other).toHaveTextContent('Omar Test')
  expect(other).not.toHaveTextContent('(you)')

  const mine = screen.getByRole('button', { name: /Team sync/ })
  expect(mine).toHaveTextContent('13:00 – 14:00')
  expect(mine).toHaveTextContent('Layla Test (you)')
})

test('another employee’s description is never shown', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  await screen.findByRole('button', { name: /Budget review/ })

  expect(screen.queryByText(/Confidential/)).not.toBeInTheDocument()
})

test('free time is summarised as the ranges that can still be booked', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  const free = await screen.findByRole('list', { name: 'Available times' })

  // It is 09:00: the 08:00 hour has passed, and the two bookings split the rest.
  expect(within(free).getAllByRole('button').map((b) => b.textContent)).toEqual([
    '09:00 – 10:00',
    '11:00 – 13:00',
    '14:00 – 18:00',
  ])
})

test('every free 30-minute slot from now on can be clicked; past and booked ones cannot', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')
  await scheduleLoaded()

  const slots = screen.getAllByRole('button', { name: /^Book from/ }).map((b) => b.getAttribute('aria-label'))

  expect(slots).toContain('Book from 09:00')
  expect(slots).toContain('Book from 09:30')
  expect(slots).toContain('Book from 17:30')
  expect(slots).not.toContain('Book from 08:00') // already past
  expect(slots).not.toContain('Book from 08:30')
  expect(slots).not.toContain('Book from 10:00') // booked
  expect(slots).not.toContain('Book from 13:30')
  expect(slots).not.toContain('Book from 18:00') // the window has ended
  // 09:00-10:00 (2) + 11:00-13:00 (4) + 14:00-18:00 (8)
  expect(slots).toHaveLength(14)
})

test('an empty day says so and offers the whole day', async () => {
  createFakeApi()
  renderApp('/?date=2026-12-08')

  expect(await screen.findByText(/Nothing is booked yet/)).toBeInTheDocument()
  const free = screen.getByRole('list', { name: 'Available times' })
  expect(within(free).getByRole('button')).toHaveTextContent('08:00 – 18:00')
  expect(screen.getAllByRole('button', { name: /^Book from/ })).toHaveLength(20)
})

test('a fully booked day says there is no time left', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'All-day workshop', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '18:00'), mine: false })
  renderApp('/')

  expect(await screen.findByText('No time left to book on this day.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Book from/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /All-day workshop/ })).toBeInTheDocument()
})

test('with no office hours configured the whole day is shown', async () => {
  const api = createFakeApi()
  api.state.hours = null
  renderApp('/?date=2026-12-08')

  const free = await screen.findByRole('list', { name: 'Available times' })

  expect(within(free).getByRole('button')).toHaveTextContent('00:00 – midnight') // the end of the day reads as midnight
  expect(screen.getAllByRole('button', { name: /^Book from/ })).toHaveLength(48)
})

test('a booking running over from the previous evening is shown at the start of the day', async () => {
  const api = createFakeApi()
  api.state.hours = null
  api.addBooking({
    title: 'Overnight maintenance',
    start_at: at('2026-12-07', '22:00'),
    end_at: at('2026-12-08', '02:00'),
    mine: false,
  })
  renderApp('/?date=2026-12-08')

  const block = await screen.findByRole('button', { name: /Overnight maintenance/ })

  expect(block).toHaveTextContent('22:00 – 02:00') // its true times
  const slots = screen.getAllByRole('button', { name: /^Book from/ }).map((b) => b.getAttribute('aria-label'))
  expect(slots).not.toContain('Book from 01:30')
  expect(slots[0]).toBe('Book from 02:00')
})

test('a non-working day explains that the room cannot be booked', async () => {
  const api = createFakeApi()
  api.state.nonWorkingDays = ['2026-12-11']
  renderApp('/?date=2026-12-11')

  expect(await screen.findByText("The room can't be booked on this day.")).toBeInTheDocument() // said once
  expect(screen.queryByRole('button', { name: /^Book from/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
})

test('a booking outside the regular hours is still listed', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Early delivery', start_at: at('2026-12-08', '06:00'), end_at: at('2026-12-08', '07:00'), mine: false })
  renderApp('/?date=2026-12-08')

  expect(await screen.findByRole('heading', { name: 'Bookings outside the regular hours' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Early delivery/ })).toHaveTextContent('06:00 – 07:00')
})

// --- Loading, error and past states ---------------------------------------------------

test('shows a loading message while the schedule is fetched', async () => {
  const api = createFakeApi()
  const release = api.hold('GET', '/availability')
  renderApp('/')

  expect(await screen.findByText('Loading the schedule…')).toBeInTheDocument()
  release()

  await scheduleLoaded()
  expect(screen.queryByText('Loading the schedule…')).not.toBeInTheDocument()
})

test('a failed load shows the error with a retry that works', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  api.fail('GET', '/availability', 'network')
  const { user } = renderApp('/')

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server')
  expect(screen.queryByRole('button', { name: /^Book from/ })).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('button', { name: /Budget review/ })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('a past date can be viewed but not booked', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Last week’s review', start_at: at('2026-12-01', '10:00'), end_at: at('2026-12-01', '11:00'), mine: false })
  renderApp('/?date=2026-12-01')

  expect(await screen.findByText(/This date has passed/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Last week’s review/ })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Book$/ })).toBeDisabled()
  expect(screen.queryByRole('button', { name: /^Book from/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
})

// --- Date navigation ----------------------------------------------------------------

test('next day, previous day and today move the schedule and the address', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await scheduleLoaded()
  expect(screen.getByRole('button', { name: 'Today' })).toBeDisabled()

  await user.click(screen.getByRole('button', { name: 'Next day' }))
  expect(await screen.findByRole('heading', { name: 'Monday 7 December 2026' })).toBeInTheDocument()
  expect(location()).toBe('/?date=2026-12-07')

  await user.click(screen.getByRole('button', { name: 'Next day' }))
  expect(await screen.findByRole('heading', { name: 'Tuesday 8 December 2026' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Previous day' }))
  expect(await screen.findByRole('heading', { name: 'Monday 7 December 2026' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Today' }))
  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
  expect(location()).toBe('/')

  const requested = api.callsTo('GET', '/availability').length
  expect(requested).toBeGreaterThanOrEqual(3) // each new day was fetched
})

test('each day shows its own bookings', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  api.addBooking({ title: 'Tomorrow’s workshop', start_at: at('2026-12-07', '09:00'), end_at: at('2026-12-07', '12:00'), mine: false })
  const { user } = renderApp('/')
  await screen.findByRole('button', { name: /Budget review/ })

  await user.click(screen.getByRole('button', { name: 'Next day' }))

  expect(await screen.findByRole('button', { name: /Tomorrow’s workshop/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Budget review/ })).not.toBeInTheDocument()
})

test('the date picker jumps straight to a date', async () => {
  createFakeApi()
  renderApp('/')
  await scheduleLoaded()

  fireEvent.change(screen.getByLabelText('Go to date'), { target: { value: '2026-12-25' } })

  expect(await screen.findByRole('heading', { name: 'Friday 25 December 2026' })).toBeInTheDocument()
  expect(location()).toBe('/?date=2026-12-25')
})

test('a date in the address is opened directly, and a bad one falls back to today', async () => {
  createFakeApi()
  renderApp('/?date=2026-12-09')
  expect(await screen.findByRole('heading', { name: 'Wednesday 9 December 2026' })).toBeInTheDocument()
})

test('an invalid date in the address falls back to today', async () => {
  const api = createFakeApi()
  renderApp('/?date=not-a-date')

  expect(await screen.findByRole('heading', { name: /Sunday 6 December 2026/ })).toBeInTheDocument()
  await scheduleLoaded()
  expect(api.callsTo('GET', '/availability')).toHaveLength(1)
})

// --- Timeline affordances -------------------------------------------------------------

test('free slots show their time without hovering, so they read as bookable on touch screens', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')
  await scheduleLoaded()

  expect(screen.getByRole('button', { name: 'Book from 09:30' })).toHaveTextContent('09:30')
  const timeline = screen.getByRole('region', { name: 'Timeline' })
  expect(within(timeline).getByRole('group', { name: 'Time slots' })).toBeInTheDocument()
})

// --- Your next booking ----------------------------------------------------------------

async function nextBookingPanel() {
  return within(await screen.findByRole('region', { name: 'Your next booking' }))
}

test('the next booking panel shows the signed-in employee’s soonest upcoming booking', async () => {
  const api = createFakeApi()
  withTwoBookings(api) // Omar's 10:00 booking is sooner, but not Layla's
  api.addBooking({ title: 'Later planning', start_at: at('2026-12-08', '10:00'), end_at: at('2026-12-08', '11:00') })
  const { user } = renderApp('/')

  const panel = await nextBookingPanel()
  expect(await panel.findByText('Team sync')).toBeInTheDocument()
  expect(panel.getByText('Today')).toBeInTheDocument()
  expect(panel.getByText(/13:00 – 14:00/)).toBeInTheDocument()
  expect(panel.queryByText('Budget review')).not.toBeInTheDocument()
  expect(panel.queryByText('Later planning')).not.toBeInTheDocument()
  expect(panel.queryByRole('button', { name: 'Show on schedule' })).not.toBeInTheDocument() // already shown

  await user.click(panel.getByRole('button', { name: 'View details' }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Team sync' }))
  expect(dialog.getByText('(you)')).toBeInTheDocument()
})

test('with no upcoming bookings the panel says so', async () => {
  createFakeApi()
  renderApp('/')

  expect(await (await nextBookingPanel()).findByText('No upcoming bookings.')).toBeInTheDocument()
})

test('a next booking on another day can be opened on the schedule', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Kick-off', start_at: at('2026-12-07', '10:00'), end_at: at('2026-12-07', '11:00') })
  const { user } = renderApp('/')

  const panel = await nextBookingPanel()
  expect(await panel.findByText('Tomorrow')).toBeInTheDocument()

  await user.click(panel.getByRole('button', { name: 'Show on schedule' }))

  expect(await screen.findByRole('heading', { name: 'Monday 7 December 2026' })).toBeInTheDocument()
  expect(location()).toBe('/?date=2026-12-07')
})

test('a failed load of your bookings does not affect the schedule and can be retried', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  api.fail('GET', '/bookings/mine', { status: 500 })
  const { user } = renderApp('/')

  const panel = await nextBookingPanel()
  expect(await panel.findByText('Your bookings could not be loaded.')).toBeInTheDocument()
  expect(await screen.findByRole('button', { name: /Budget review/ })).toBeInTheDocument() // schedule still works

  await user.click(panel.getByRole('button', { name: 'Retry' }))

  expect(await panel.findByText('Team sync')).toBeInTheDocument()
})
