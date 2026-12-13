import { fireEvent, screen, within } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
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

const HQ = 'Classroom'
const SUNDAY = 'Sunday 6 December 2026'

function location() {
  return screen.getByTestId('location').textContent
}

/** The HQ room's column on the calendar (Day view): its slots and bookings. */
function hqColumn() {
  return within(screen.getByRole('group', { name: HQ }))
}

/** The HQ room's column heading: name, details button, capacity and status. */
function hqHeader() {
  return within(screen.getByRole('heading', { level: 2, name: HQ }).parentElement!)
}

/** The accessible names of the free-slot buttons on the calendar, in order. */
function slotNames(): string[] {
  return screen.queryAllByRole('button', { name: /^Book .+ from \d\d:\d\d, / }).map((b) => b.getAttribute('aria-label') ?? '')
}

/** "Book Classroom from 09:30, Sunday 6 December 2026" */
function slot(time: string, day = SUNDAY, room = HQ): string {
  return `Book ${room} from ${time}, ${day}`
}

async function scheduleLoaded() {
  await screen.findByRole('list', { name: 'Legend' })
  expect(screen.getByRole('heading', { level: 2, name: HQ })).toBeInTheDocument()
}

/** The phone layout: jsdom has no matchMedia, so without this the wide layout is shown. */
function onPhone() {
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
}

// --- Availability rendering -------------------------------------------------------

test('shows the room, the date and the day at a glance', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  await scheduleLoaded()
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(SUNDAY)
  expect(screen.getByText('Kuwait time')).toBeInTheDocument()
  // Today is marked by the Today button, which stays usable.
  const todayButton = screen.getByRole('button', { name: 'Today' })
  expect(todayButton).toHaveAttribute('aria-current', 'date')
  expect(todayButton).toBeEnabled()
  expect(screen.getByRole('button', { name: 'Book a room' })).toBeEnabled()
  // The room's column: its name, its capacity (never invented for HQ) and what it is doing now.
  expect(hqHeader().getByText('Capacity not listed')).toBeInTheDocument()
  expect(hqHeader().getByText('Free until 10:00')).toBeInTheDocument()
  expect(api.callsTo('GET', '/availability')).toHaveLength(1)
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(0)
})

test('booked intervals show the title, time and who booked', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  const other = await screen.findByRole('button', { name: 'Budget review, 10:00 to 11:00, booked by Omar Test. Show details' })
  expect(other).toHaveTextContent('Budget review')
  expect(other).toHaveTextContent('10:00 – 11:00')
  expect(other).toHaveTextContent('Omar Test')
  expect(other).not.toHaveTextContent('Yours')

  const mine = screen.getByRole('button', { name: 'Team sync, 13:00 to 14:00, your booking. Show details' })
  expect(mine).toHaveTextContent('Team sync')
  expect(mine).toHaveTextContent('13:00 – 14:00')
  expect(mine).toHaveTextContent('Yours')
  expect(mine).not.toHaveTextContent('Layla Test') // "Yours" instead of your own name

  // Both are drawn in the room's own column.
  expect(hqColumn().getByRole('button', { name: /^Budget review/ })).toBe(other)
  expect(hqColumn().getByRole('button', { name: /^Team sync/ })).toBe(mine)
})

test('another employee’s description is never shown', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')

  await screen.findByRole('button', { name: /Budget review/ })

  expect(screen.queryByText(/Confidential/)).not.toBeInTheDocument()
})

test('free time is summarised as the times that can still be booked (phone)', async () => {
  onPhone()
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')

  const free = within(await screen.findByRole('list', { name: 'Available times' }))

  // It is 09:00: the 08:00 hour has passed, and the two bookings split the rest. The first nine are shown.
  expect(free.getAllByRole('button').map((b) => b.textContent)).toEqual([
    '09:00',
    '09:30',
    '11:00',
    '11:30',
    '12:00',
    '12:30',
    '14:00',
    '14:30',
    '15:00',
  ])
  expect(free.getByRole('button', { name: `Book ${HQ} from 09:00` })).toBeInTheDocument()

  const more = screen.getByRole('button', { name: 'Show all 14 times' })
  expect(more).toHaveAttribute('aria-expanded', 'false')
  await user.click(more)

  expect(free.getAllByRole('button').map((b) => b.textContent)).toEqual([
    '09:00',
    '09:30',
    '11:00',
    '11:30',
    '12:00',
    '12:30',
    '14:00',
    '14:30',
    '15:00',
    '15:30',
    '16:00',
    '16:30',
    '17:00',
    '17:30',
  ])
  const fewer = screen.getByRole('button', { name: 'Show fewer times' })
  expect(fewer).toHaveAttribute('aria-expanded', 'true')
  await user.click(fewer)
  expect(free.getAllByRole('button')).toHaveLength(9)
})

test('every free 30-minute slot from now on can be clicked; past and booked ones cannot', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')
  await scheduleLoaded()

  const slots = slotNames()

  expect(slots).toContain(slot('09:00'))
  expect(slots).toContain(slot('09:30'))
  expect(slots).toContain(slot('17:30'))
  expect(slots).not.toContain(slot('08:00')) // already past
  expect(slots).not.toContain(slot('08:30'))
  expect(slots).not.toContain(slot('10:00')) // booked
  expect(slots).not.toContain(slot('13:30'))
  expect(slots).not.toContain(slot('18:00')) // the window has ended
  // 09:00-10:00 (2) + 11:00-13:00 (4) + 14:00-18:00 (8)
  expect(slots).toHaveLength(14)
  // All of them belong to the room's column.
  expect(hqColumn().getAllByRole('button', { name: /^Book Classroom from / })).toHaveLength(14)
})

test('an empty day says so and offers the whole day', async () => {
  createFakeApi()
  renderApp('/?date=2026-12-08')

  expect(await screen.findByText('Nothing is booked yet. Choose any available time to book it.')).toBeInTheDocument()
  const slots = slotNames()
  expect(slots).toHaveLength(20)
  expect(slots[0]).toBe(slot('08:00', 'Tuesday 8 December 2026'))
  expect(slots[slots.length - 1]).toBe(slot('17:30', 'Tuesday 8 December 2026'))
  expect(hqHeader().getByText('No bookings')).toBeInTheDocument()
})

test('the empty-day hint is pinned with the toolbar, so the opening scroll never hides it', async () => {
  createFakeApi()
  renderApp('/?date=2026-12-08')

  const hint = await screen.findByText('Nothing is booked yet. Choose any available time to book it.')
  // The toolbar is the sticky bar holding the date heading and the Book button.
  const toolbar = screen.getByRole('heading', { level: 1, name: 'Tuesday 8 December 2026' }).closest('.sticky')!
  expect(toolbar).toContainElement(hint)
  expect(toolbar).toContainElement(screen.getByRole('button', { name: 'Book a room' }))
  // Shown once, not also above the calendar.
  expect(screen.getAllByText(/Nothing is booked yet/)).toHaveLength(1)
})

test('on a phone the empty-day hint stays with the day’s notices', async () => {
  onPhone()
  createFakeApi()
  renderApp('/?date=2026-12-08')

  const hint = await screen.findByText('Nothing is booked yet. Choose any available time to book it.')
  expect(hint.closest('.sticky')).toBeNull()
  expect(screen.getByRole('region', { name: 'Room schedule' })).toContainElement(hint)
})

test('a fully booked day says there is no time left', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'All-day workshop', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '18:00'), mine: false })
  renderApp('/')

  expect(await screen.findByRole('button', { name: /All-day workshop/ })).toBeInTheDocument()
  expect(slotNames()).toHaveLength(0)
  // It is 09:00, inside the workshop: the room is booked until the end of the window.
  expect(hqHeader().getByText('Booked until 18:00')).toBeInTheDocument()
  expect(screen.queryByText(/Nothing is booked yet/)).not.toBeInTheDocument()
})

test('a fully booked day says there is no time left (phone)', async () => {
  onPhone()
  const api = createFakeApi()
  api.addBooking({ title: 'All-day workshop', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '18:00'), mine: false })
  renderApp('/')

  expect(await screen.findByText('No time left to book on this day.')).toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /All-day workshop/ })).toBeInTheDocument()
})

test('another day shows how many bookings it has; a day with no bookable time left reads "Fully booked"', async () => {
  const api = createFakeApi()
  api.addBooking({
    title: 'All-day workshop',
    start_at: at('2026-12-08', '08:00'),
    end_at: at('2026-12-08', '18:00'),
    mine: false,
  })
  // Today: booked until 09:00 and again from 09:15, so the free quarter hour cannot be booked.
  api.addBooking({ title: 'Early call', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '09:00'), mine: false })
  api.addBooking({ title: 'Long session', start_at: at(TODAY, '09:15'), end_at: at(TODAY, '18:00'), mine: false })
  const { user } = renderApp('/')

  expect(await screen.findByRole('button', { name: /Long session/ })).toBeInTheDocument()
  expect(hqHeader().getByText('Fully booked')).toBeInTheDocument()
  expect(slotNames()).toHaveLength(0)

  await user.click(screen.getByRole('button', { name: 'Next day' }))
  await user.click(screen.getByRole('button', { name: 'Next day' }))
  expect(await screen.findByRole('button', { name: /All-day workshop/ })).toBeInTheDocument()
  expect(hqHeader().getByText('1 booking')).toBeInTheDocument()
  expect(slotNames()).toHaveLength(0)
})

test('loading the schedule is announced from a live region that stays mounted', async () => {
  const api = createFakeApi()
  const release = api.hold('GET', '/availability')
  renderApp('/')

  const region = await screen.findByText('Loading the schedule for Sunday 6 December 2026.')
  expect(region).toHaveAttribute('aria-live', 'polite')
  expect(screen.getByText('Loading the schedule…')).toBeInTheDocument() // the visible notice
  release()
  await scheduleLoaded()
  // Emptied, not removed, so the next load is heard too.
  expect(region).toBeInTheDocument()
  expect(region).toBeEmptyDOMElement()
})

test('after office hours today the room reads "Closed for today", not "Fully booked"', async () => {
  createFakeApi()
  renderApp('/')
  // After renderApp, which fixes the clock at 09:00; the schedule mounts once the session is checked.
  vi.setSystemTime(new Date(at(TODAY, '18:30')))

  await scheduleLoaded()
  expect(hqHeader().getByText('Closed for today')).toBeInTheDocument()
  expect(hqHeader().queryByText('Fully booked')).not.toBeInTheDocument()
  expect(slotNames()).toHaveLength(0)
})

test('after office hours today the phone layout reads "Closed for today"', async () => {
  onPhone()
  createFakeApi()
  renderApp('/')
  // After renderApp, which fixes the clock at 09:00; the schedule mounts once the session is checked.
  vi.setSystemTime(new Date(at(TODAY, '18:30')))

  expect(await screen.findByText('Closed for today')).toBeInTheDocument()
  expect(screen.queryByText('Fully booked')).not.toBeInTheDocument()
})

test('with no office hours configured the whole day is shown', async () => {
  const api = createFakeApi()
  api.state.hours = null
  renderApp('/?date=2026-12-08')
  await scheduleLoaded()

  const slots = slotNames()
  expect(slots).toHaveLength(48)
  expect(slots[0]).toBe(slot('00:00', 'Tuesday 8 December 2026'))
  expect(slots[47]).toBe(slot('23:30', 'Tuesday 8 December 2026'))
})

test('with no office hours the phone agenda shows the day running to midnight', async () => {
  onPhone()
  const api = createFakeApi()
  api.state.hours = null
  renderApp('/?date=2026-12-08')

  expect(await screen.findByRole('heading', { name: 'Schedule' })).toBeInTheDocument()
  expect(screen.getByText('00:00 – midnight')).toBeInTheDocument() // the end of the day reads as midnight
  expect(screen.getByText('Available')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Show all 48 times' })).toBeInTheDocument()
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
  // Its accessible name says which day it began on, so it never reads as running backwards.
  expect(block).toHaveAccessibleName(/^Overnight maintenance, Monday 7 December 2026 at 22:00 to 02:00, booked by /)
  const slots = slotNames()
  expect(slots).not.toContain(slot('01:30', 'Tuesday 8 December 2026'))
  expect(slots[0]).toBe(slot('02:00', 'Tuesday 8 December 2026'))
})

test('a non-working day explains that the room cannot be booked', async () => {
  const api = createFakeApi()
  api.state.nonWorkingDays = ['2026-12-11']
  renderApp('/?date=2026-12-11')

  expect(await screen.findByText("The room can't be booked on this day.")).toBeInTheDocument() // said once
  expect(slotNames()).toHaveLength(0)
  expect(screen.queryByRole('region', { name: 'Room calendar' })).not.toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
})

test('with several rooms closed on a day, the message names the rooms', async () => {
  const api = createFakeApi()
  api.state.rooms.push({
    id: 'b0a2d000-0000-4000-8000-000000000030',
    name: 'Annex',
    capacity: 6,
    description: null,
    amenities: [],
    is_active: true,
  })
  api.state.nonWorkingDays = ['2026-12-11']
  renderApp('/?date=2026-12-11')

  expect(await screen.findByText("The rooms can't be booked on this day.")).toBeInTheDocument()
  expect(screen.queryByText("The room can't be booked on this day.")).not.toBeInTheDocument()
})

test('a booking outside the regular hours is still listed', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Early delivery', start_at: at('2026-12-08', '06:00'), end_at: at('2026-12-08', '07:00'), mine: false })
  renderApp('/?date=2026-12-08')

  expect(await screen.findByRole('heading', { name: 'Bookings outside the regular hours' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Early delivery/ })).toHaveTextContent('06:00 – 07:00')
})

test('on a closed day a booking is still listed, under "Bookings on this day"', async () => {
  const api = createFakeApi()
  api.state.nonWorkingDays = ['2026-12-11']
  api.addBooking({ title: 'Weekend delivery', start_at: at('2026-12-11', '10:00'), end_at: at('2026-12-11', '11:00'), mine: false })
  renderApp('/?date=2026-12-11')

  expect(await screen.findByRole('heading', { name: 'Bookings on this day' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Weekend delivery/ })).toHaveTextContent('10:00 – 11:00')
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
  expect(slotNames()).toHaveLength(0)

  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('button', { name: /Budget review/ })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('a past date can be viewed but not booked', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Last week’s review', start_at: at('2026-12-01', '10:00'), end_at: at('2026-12-01', '11:00'), mine: false })
  renderApp('/?date=2026-12-01')

  expect(await screen.findByText('This date has passed. You can view it but not book it.')).toBeInTheDocument()
  expect(
    screen.getByRole('button', { name: 'Last week’s review, 10:00 to 11:00, booked by Omar Test, ended. Show details' }),
  ).toHaveTextContent('Ended')
  expect(screen.getByRole('button', { name: 'Book a room' })).toBeDisabled()
  expect(slotNames()).toHaveLength(0)
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
})

test('a past date can be viewed but not booked (phone)', async () => {
  onPhone()
  const api = createFakeApi()
  api.addBooking({ title: 'Last week’s review', start_at: at('2026-12-01', '10:00'), end_at: at('2026-12-01', '11:00'), mine: false })
  renderApp('/?date=2026-12-01')

  expect(await screen.findByText('This date has passed. You can view it but not book it.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Last week’s review.*, ended\. Show details/ })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Book this room' })).toBeDisabled()
  expect(screen.queryByRole('list', { name: 'Available times' })).not.toBeInTheDocument()
})

// --- Date navigation ----------------------------------------------------------------

test('next day, previous day and today move the schedule and the address', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  await scheduleLoaded()
  expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')

  await user.click(screen.getByRole('button', { name: 'Next day' }))
  expect(await screen.findByRole('heading', { name: 'Monday 7 December 2026' })).toBeInTheDocument()
  expect(location()).toBe('/?date=2026-12-07')
  expect(screen.getByRole('button', { name: 'Today' })).not.toHaveAttribute('aria-current')
  expect(screen.getByRole('button', { name: 'Today' })).toBeEnabled()

  await user.click(screen.getByRole('button', { name: 'Next day' }))
  expect(await screen.findByRole('heading', { name: 'Tuesday 8 December 2026' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Previous day' }))
  expect(await screen.findByRole('heading', { name: 'Monday 7 December 2026' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Today' }))
  expect(await screen.findByRole('heading', { name: SUNDAY })).toBeInTheDocument()
  expect(location()).toBe('/')
  expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')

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

  expect(await screen.findByRole('heading', { name: SUNDAY })).toBeInTheDocument()
  await scheduleLoaded()
  expect(api.callsTo('GET', '/availability')).toHaveLength(1)
})

// --- Calendar affordances -------------------------------------------------------------

test('free slots show their time without hovering, so they read as bookable on touch screens', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  renderApp('/')
  await scheduleLoaded()

  const calendar = within(screen.getByRole('region', { name: 'Room calendar' }))
  const free = within(calendar.getByRole('group', { name: HQ })).getByRole('button', { name: slot('09:30') })
  expect(free).toHaveTextContent('09:30')
  const legend = within(calendar.getByRole('list', { name: 'Legend' }))
  expect(legend.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
    'Available: select a half hour',
    'Booked',
    'Your booking',
    'Ended',
  ])
})

// --- Your bookings live on My Bookings ------------------------------------------------

test('the schedule does not load or show your upcoming bookings; My Bookings does', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  await scheduleLoaded()

  expect(screen.queryByRole('region', { name: 'Your next booking' })).not.toBeInTheDocument()
  expect(api.callsTo('GET', '/bookings/mine')).toHaveLength(0)

  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'My Bookings' }))

  const mine = await screen.findByRole('button', { name: /Team sync/ })
  expect(mine).toHaveTextContent('13:00 – 14:00')
  expect(screen.queryByRole('button', { name: /Budget review/ })).not.toBeInTheDocument()
})
