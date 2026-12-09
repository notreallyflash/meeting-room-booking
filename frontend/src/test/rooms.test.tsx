import type { QueryClient } from '@tanstack/react-query'
import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { at, MEETING_ROOM, createFakeApi, HQ_ROOM, HUDDLE_ROOM, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** For tests that render several rooms over several views: slower than most on a loaded machine. */
const SLOW = 15_000

/** Three active rooms. By name: Classroom (the HQ room), Huddle Room, Meeting Room. */
function withRooms(api: FakeApi) {
  api.state.rooms.push({ ...MEETING_ROOM }, { ...HUDDLE_ROOM })
}

function location() {
  return screen.getByTestId('location').textContent
}

/** The column headings of the calendar, in order: room names (Day view). */
function columnNames(): string[] {
  const calendar = within(screen.getByRole('region', { name: 'Room calendar' }))
  return calendar.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent ?? '')
}

/** A room's column on the calendar (Day view): its free slots and bookings. */
function column(name: string) {
  return within(screen.getByRole('group', { name }))
}

/** A room's column heading (Day view): name, details button, capacity and status. */
function header(name: string) {
  return within(screen.getByRole('heading', { level: 2, name }).parentElement!)
}

async function scheduleLoaded() {
  await screen.findByRole('list', { name: 'Legend' })
}

function optionTexts(select: HTMLElement): string[] {
  return within(select)
    .getAllByRole('option')
    .map((option) => option.textContent ?? '')
}

/** The room_id of every schedule request, in order. */
function scheduleRooms(api: FakeApi): (string | null)[] {
  return api.callsTo('GET', '/availability').map((call) => new URLSearchParams(call.query).get('room_id'))
}

/** [room_id, date] of every schedule request, in order. */
function scheduleRequests(api: FakeApi): [string | null, string | null][] {
  return api.callsTo('GET', '/availability').map((call) => {
    const query = new URLSearchParams(call.query)
    return [query.get('room_id'), query.get('date')]
  })
}

/** Keys of cached schedules that hold data (not the idle entry used while no room is known). */
function cachedScheduleKeys(queryClient: QueryClient): unknown[][] {
  return queryClient
    .getQueryCache()
    .getAll()
    .filter((query) => query.queryKey[0] === 'availability' && query.state.data !== undefined)
    .map((query) => [...query.queryKey])
}

async function openNewBooking(user: UserEvent, roomName: string) {
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = await screen.findByRole('dialog', { name: `Book ${roomName}` })
  await waitFor(() => expect(within(dialog).getByLabelText('Start')).toBeEnabled())
  return within(dialog)
}

/** Open a room's details popover from its column heading and press Show week. */
async function showWeekOf(user: UserEvent, name: string) {
  await user.click(screen.getByRole('button', { name: `${name} details` }))
  await user.click(within(screen.getByRole('dialog', { name })).getByRole('button', { name: 'Show week' }))
}

// --- Rooms on the schedule ------------------------------------------------------------------

test('with several rooms, the schedule shows every room side by side, in name order', async () => {
  const api = createFakeApi()
  withRooms(api)
  renderApp('/')
  await scheduleLoaded()

  expect(columnNames()).toEqual(['Classroom', 'Huddle Room', 'Meeting Room'])
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument() // nothing to pick: all rooms are shown
  expect(header('Meeting Room').getByText('Up to 10 people')).toBeInTheDocument()
  expect(header('Classroom').getByText('Capacity not listed')).toBeInTheDocument()
  expect(header('Huddle Room').getByText('Up to 4 people')).toBeInTheDocument()
  // One request per room for the day, each naming its room.
  expect(scheduleRequests(api)).toEqual(
    expect.arrayContaining([
      [MEETING_ROOM.id, TODAY],
      [HQ_ROOM.id, TODAY],
      [HUDDLE_ROOM.id, TODAY],
    ]),
  )
  expect(scheduleRequests(api)).toHaveLength(3)
  // Each column offers its own free slots.
  for (const name of ['Classroom', 'Huddle Room', 'Meeting Room']) {
    expect(column(name).getByRole('button', { name: `Book ${name} from 09:30, Sunday 6 December 2026` })).toBeInTheDocument()
  }
  expect(location()).toBe('/') // the default room is not written into the URL
})

test('with a single room there is nothing to choose, and no capacity is invented for HQ', async () => {
  createFakeApi()
  renderApp('/')
  await scheduleLoaded()

  expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Change room/ })).not.toBeInTheDocument()
  expect(columnNames()).toEqual(['Classroom'])
  expect(header('Classroom').getByText('Capacity not listed')).toBeInTheDocument()
  expect(header('Classroom').queryByText(/people/)).not.toBeInTheDocument()
  expect(screen.queryByRole('list', { name: 'Amenities' })).not.toBeInTheDocument()
})

test('each room’s bookings appear only in the column of that room', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Board meeting', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), room_id: MEETING_ROOM.id, mine: false })
  api.addBooking({ title: 'Huddle stand-up', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '10:30'), room_id: HUDDLE_ROOM.id, mine: false })
  renderApp('/')
  await screen.findByRole('button', { name: /Board meeting/ })

  expect(column('Meeting Room').getByRole('button', { name: /Board meeting/ })).toBeInTheDocument()
  expect(column('Meeting Room').queryByRole('button', { name: /Huddle stand-up/ })).not.toBeInTheDocument()
  expect(column('Huddle Room').getByRole('button', { name: /Huddle stand-up/ })).toBeInTheDocument()
  expect(column('Huddle Room').queryByRole('button', { name: /Board meeting/ })).not.toBeInTheDocument()
  expect(column('Classroom').queryAllByRole('button', { name: /Show details$/ })).toHaveLength(0)
})

test('choosing a room shows only its bookings and keeps it in the URL across weeks and views', { timeout: SLOW }, async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Board meeting', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), room_id: MEETING_ROOM.id, mine: false })
  api.addBooking({ title: 'Huddle stand-up', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '10:30'), room_id: HUDDLE_ROOM.id, mine: false })
  const { user } = renderApp('/')
  await screen.findByRole('button', { name: /Board meeting/ })

  // Choosing Huddle Room: its week, and nothing from the other rooms.
  await showWeekOf(user, 'Huddle Room')

  expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}&view=week`)
  expect(await screen.findByRole('button', { name: /Huddle stand-up/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Board meeting/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Room: Huddle Room. Change room' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Next week' }))
  expect(location()).toBe(`/?date=2026-12-13&room=${HUDDLE_ROOM.id}&view=week`)
  expect(screen.getByRole('button', { name: 'Room: Huddle Room. Change room' })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Today' }))
  expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}&view=week`)

  // Back to the Day view: every room again, and the room stays chosen for booking.
  await user.click(screen.getByRole('button', { name: 'Day' }))
  expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}`)
  await scheduleLoaded()
  expect(columnNames()).toEqual(['Classroom', 'Huddle Room', 'Meeting Room'])
  await openNewBooking(user, 'Huddle Room')
})

test('a link to a room and day opens that day, and that room’s week', { timeout: SLOW }, async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user, unmount } = renderApp(`/?date=2026-12-07&room=${HUDDLE_ROOM.id}`)
  await scheduleLoaded()

  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Monday 7 December 2026')
  expect(api.callsTo('GET', '/availability').map((call) => new URLSearchParams(call.query).get('date'))).toEqual([
    '2026-12-07',
    '2026-12-07',
    '2026-12-07',
  ])
  // The linked room is the one Book a room starts on, on the linked day.
  const dialog = await openNewBooking(user, 'Huddle Room')
  expect(dialog.getByLabelText('Date')).toHaveValue('2026-12-07')
  unmount()

  const before = api.callsTo('GET', '/availability').length
  renderApp(`/?date=2026-12-07&room=${HUDDLE_ROOM.id}&view=week`)
  await scheduleLoaded()
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('6 – 12 December 2026')
  expect(screen.getByRole('button', { name: 'Room: Huddle Room. Change room' })).toBeInTheDocument()
  expect(scheduleRooms(api).slice(before)).toEqual(Array(7).fill(HUDDLE_ROOM.id))
})

test('each room’s schedule is cached under its own key, so rooms never share data', { timeout: SLOW }, async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'HQ catch-up', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), mine: false })
  const { user, queryClient } = renderApp('/')
  await scheduleLoaded()

  expect(await column('Classroom').findByRole('button', { name: /HQ catch-up/ })).toBeInTheDocument()
  expect(column('Meeting Room').queryByRole('button', { name: /HQ catch-up/ })).not.toBeInTheDocument()
  expect(column('Huddle Room').queryByRole('button', { name: /HQ catch-up/ })).not.toBeInTheDocument()
  expect(cachedScheduleKeys(queryClient)).toEqual(
    expect.arrayContaining([
      ['availability', MEETING_ROOM.id, TODAY],
      ['availability', HQ_ROOM.id, TODAY],
      ['availability', HUDDLE_ROOM.id, TODAY],
    ]),
  )
  expect(cachedScheduleKeys(queryClient)).toHaveLength(3)

  // Meeting Room's week: its own entries; today's is the one already loaded for the Day view.
  await showWeekOf(user, 'Meeting Room')
  await waitFor(() => expect(cachedScheduleKeys(queryClient)).toHaveLength(9))
  await scheduleLoaded()
  expect(screen.queryByRole('button', { name: /HQ catch-up/ })).not.toBeInTheDocument()
  for (const day of ['2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-12']) {
    expect(cachedScheduleKeys(queryClient)).toContainEqual(['availability', MEETING_ROOM.id, day])
  }
  expect(scheduleRequests(api).filter(([room, day]) => room === MEETING_ROOM.id && day === TODAY)).toHaveLength(1)
  // Every request named its room; no other room's week was asked for.
  expect(scheduleRooms(api)).not.toContain(null)
  expect(scheduleRooms(api).filter((room) => room === HQ_ROOM.id)).toHaveLength(1)
  expect(scheduleRooms(api).filter((room) => room === HUDDLE_ROOM.id)).toHaveLength(1)
})

test('a link to a room that is no longer listed falls back to the first room, with a notice', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.state.rooms.find((room) => room.id === HUDDLE_ROOM.id)!.is_active = false
  const { user } = renderApp(`/?room=${HUDDLE_ROOM.id}&view=week`)
  await scheduleLoaded()

  expect(screen.getByText('That room is no longer available. Showing Classroom instead.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Room: Classroom. Change room' })).toBeInTheDocument()
  expect(scheduleRooms(api)).not.toContain(HUDDLE_ROOM.id) // the unlisted room is never asked for
  expect(new Set(scheduleRooms(api))).toEqual(new Set([HQ_ROOM.id]))

  await user.click(screen.getByRole('button', { name: 'Room: Classroom. Change room' }))
  const picker = within(await screen.findByRole('dialog', { name: 'Choose a room' }))
  expect(picker.getAllByRole('radio').map((radio) => radio.getAttribute('value'))).toEqual([HQ_ROOM.id, MEETING_ROOM.id])
})

test('a link to a room that is no longer listed: the Day view shows the listed rooms only', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.state.rooms.find((room) => room.id === HUDDLE_ROOM.id)!.is_active = false
  renderApp(`/?room=${HUDDLE_ROOM.id}`)
  await scheduleLoaded()

  expect(screen.getByText('That room is no longer available. Showing Classroom instead.')).toBeInTheDocument()
  expect(columnNames()).toEqual(['Classroom', 'Meeting Room'])
  expect(scheduleRooms(api)).not.toContain(HUDDLE_ROOM.id)
})

test('if the room list cannot be loaded, the error is shown with a way to try again', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.fail('GET', '/rooms', { status: 500 })
  const { user } = renderApp('/')

  expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  expect(screen.getByRole('button', { name: 'Book a room' })).toBeDisabled()
  expect(api.callsTo('GET', '/availability')).toHaveLength(0)

  await user.click(screen.getByRole('button', { name: 'Try again' }))
  await scheduleLoaded()
  expect(columnNames()).toEqual(['Classroom', 'Huddle Room', 'Meeting Room'])
  expect(screen.getByRole('button', { name: 'Book a room' })).toBeEnabled()
})

// --- Booking a room ------------------------------------------------------------------------

test('the dialog starts on the room shown, and books the room chosen in it', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')

  const room = dialog.getByLabelText('Room')
  expect(room).toHaveDisplayValue('Meeting Room (up to 10 people)')
  expect(optionTexts(room)).toEqual(['Classroom', 'Huddle Room (up to 4 people)', 'Meeting Room (up to 10 people)'])

  await user.selectOptions(room, 'Huddle Room (up to 4 people)')
  expect(screen.getByRole('dialog', { name: 'Book Huddle Room' })).toBeInTheDocument()
  expect(dialog.getByLabelText(/Attendees/)).toHaveAccessibleDescription('Huddle Room holds up to 4 people.')
  await user.type(dialog.getByLabelText('Title'), 'Stand-up')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '11:30 (30 min)')
  await user.type(dialog.getByLabelText(/Attendees/), '3')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  // Several rooms are on screen (Day view), so the confirmation says where.
  expect(await screen.findByRole('status')).toHaveTextContent(
    'Booked in Huddle Room: Stand-up, Sun 6 Dec 2026, 11:00 – 11:30.',
  )
  const [request] = api.callsTo('POST', '/bookings')
  expect(request.body).toEqual({
    title: 'Stand-up',
    description: null,
    start_at: '2026-12-06T08:00:00.000Z',
    end_at: '2026-12-06T08:30:00.000Z',
    room_id: HUDDLE_ROOM.id,
    attendee_count: 3,
  })
  expect(api.state.bookings[0].room_id).toBe(HUDDLE_ROOM.id)
})

test('the dialog offers the free times of the room chosen in it', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Board meeting', start_at: at(TODAY, '09:00'), end_at: at(TODAY, '12:00'), room_id: MEETING_ROOM.id, mine: false })
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('09:00')

  await user.selectOptions(dialog.getByLabelText('Room'), 'Classroom')

  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).toContain('09:00'))
  expect(scheduleRooms(api)).toContain(HQ_ROOM.id)
})

test('HQ has no attendee field, and a count typed for another room is never sent for it', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  await user.type(dialog.getByLabelText(/Attendees/), '8')

  await user.selectOptions(dialog.getByLabelText('Room'), 'Classroom')

  expect(dialog.queryByLabelText(/Attendees/)).not.toBeInTheDocument()
  await user.type(dialog.getByLabelText('Title'), 'Catch-up')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked in Classroom: Catch-up')
  const [request] = api.callsTo('POST', '/bookings')
  expect(request.body).toMatchObject({ room_id: HQ_ROOM.id })
  expect(Object.keys(request.body as object)).not.toContain('attendee_count')
})

test('the attendee count is optional, and checked against the room’s capacity before sending', async () => {
  const api = createFakeApi()
  withRooms(api)
  // The Week view shows one room (Meeting Room, chosen), so the confirmation need not name it.
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}&view=week`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  await user.type(dialog.getByLabelText('Title'), 'Quarterly review')
  const attendees = dialog.getByLabelText(/Attendees/)
  expect(attendees).toHaveAttribute('max', '10')

  await user.type(attendees, '11')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(dialog.getByText('Meeting Room holds at most 10 people.')).toBeInTheDocument()
  expect(attendees).toBeInvalid()

  await user.clear(attendees)
  await user.type(attendees, '0')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(dialog.getByText('Enter a whole number of people, or leave it empty.')).toBeInTheDocument()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  await user.clear(attendees)
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Quarterly review') // the only room on screen
  const [request] = api.callsTo('POST', '/bookings')
  expect(request.body).toMatchObject({ room_id: MEETING_ROOM.id })
  expect(Object.keys(request.body as object)).not.toContain('attendee_count')
})

test('a capacity the server has since lowered is reported in its words, and the room list refreshes', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  api.state.rooms.find((room) => room.id === MEETING_ROOM.id)!.capacity = 6
  const roomLists = api.callsTo('GET', '/rooms').length

  await user.type(dialog.getByLabelText('Title'), 'Quarterly review')
  await user.type(dialog.getByLabelText(/Attendees/), '8')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('This room holds at most 6 people.')
  await waitFor(() => expect(api.callsTo('GET', '/rooms')).toHaveLength(roomLists + 1))
  await waitFor(() => expect(dialog.getByLabelText(/Attendees/)).toHaveAttribute('max', '6'))
})

test('a conflict names the room, and the same time in another room can still be booked', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), room_id: MEETING_ROOM.id, mine: false })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('alert')).toHaveTextContent(
    'That time has just been booked by someone else. The available times in Meeting Room have been updated',
  )

  await user.selectOptions(dialog.getByLabelText('Room'), 'Huddle Room (up to 4 people)')
  expect(dialog.queryByRole('alert')).not.toBeInTheDocument() // that conflict was about Meeting Room
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).toContain('11:00'))
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Booked in Huddle Room: Design review, Sun 6 Dec 2026, 11:00 – 12:00.')
  const confirmed = api.state.bookings.filter((booking) => booking.status === 'confirmed')
  expect(confirmed.map((booking) => [booking.room_id, booking.start_at])).toEqual([
    [MEETING_ROOM.id, at(TODAY, '11:00')],
    [HUDDLE_ROOM.id, at(TODAY, '11:00')],
  ])
})

test('a room deactivated while the dialog is open is explained, and leaves the list', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')
  await user.selectOptions(dialog.getByLabelText('Room'), 'Huddle Room (up to 4 people)')
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeEnabled())
  api.state.rooms.find((room) => room.id === HUDDLE_ROOM.id)!.is_active = false

  await user.type(dialog.getByLabelText('Title'), 'Stand-up')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent(
    'Huddle Room is no longer available for booking. Please choose another room.',
  )
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Room'))).not.toContain('Huddle Room (up to 4 people)'))
  expect(api.state.bookings).toHaveLength(0)
})

// --- Rooms in My Bookings and booking details ----------------------------------------------

test('My Bookings names each booking’s room and its attendee count', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.state.rooms.push({ ...HUDDLE_ROOM, id: 'b0a2d000-0000-4000-8000-000000000099', name: 'Old Annex', is_active: false })
  api.addBooking({ title: 'Board meeting', start_at: at('2026-12-07', '10:00'), end_at: at('2026-12-07', '11:00'), room_id: MEETING_ROOM.id, attendee_count: 8 })
  api.addBooking({ title: 'HQ catch-up', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  api.addBooking({ title: 'Annex chat', start_at: at('2026-12-08', '10:00'), end_at: at('2026-12-08', '11:00'), room_id: 'b0a2d000-0000-4000-8000-000000000099' })
  renderApp('/bookings')

  const board = await screen.findByRole('button', { name: /Board meeting/ })
  await waitFor(() => expect(board).toHaveTextContent('Meeting Room'))
  expect(board).toHaveTextContent('8 people')
  const hq = screen.getByRole('button', { name: /HQ catch-up/ })
  expect(hq).toHaveTextContent('Classroom')
  expect(hq).not.toHaveTextContent(/people|person/) // no count was given
  // A deactivated room is not listed by GET /rooms; the booking still shows, without its name.
  expect(screen.getByRole('button', { name: /Annex chat/ })).toHaveTextContent('Room no longer available')
})

test('booking details show the room, and the attendee count to the owner; cancelling still works', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Board meeting', start_at: at('2026-12-07', '10:00'), end_at: at('2026-12-07', '11:00'), room_id: MEETING_ROOM.id, attendee_count: 8 })
  const { user } = renderApp('/bookings')

  await user.click(await screen.findByRole('button', { name: /Board meeting/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Board meeting' }))
  expect(dialog.getByText('Room').nextSibling).toHaveTextContent('Meeting Room')
  expect(dialog.getByText('Attendees').nextSibling).toHaveTextContent('8 people')

  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
  await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Cancelled: Board meeting')
  expect(api.state.bookings[0].status).toBe('cancelled')
})

test('details of someone else’s booking name the room but not their attendee count', async () => {
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Board meeting', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), room_id: MEETING_ROOM.id, attendee_count: 8, mine: false })
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: /Board meeting/ }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Board meeting' }))
  expect(dialog.getByText('Room').nextSibling).toHaveTextContent('Meeting Room')
  expect(dialog.queryByText('Attendees')).not.toBeInTheDocument()
})

test('with several rooms on screen, the confirmation always names the room booked', async () => {
  const api = createFakeApi()
  withRooms(api)
  const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)
  const dialog = await openNewBooking(user, 'Meeting Room')

  await user.type(dialog.getByLabelText('Title'), 'Quarterly review')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  // Meeting Room is the room the dialog started on, but the Day view shows three rooms.
  expect(await screen.findByRole('status')).toHaveTextContent('Booked in Meeting Room: Quarterly review')
  expect(await column('Meeting Room').findByRole('button', { name: /Quarterly review/ })).toBeInTheDocument()
})

test('your booking in another room appears in that room’s column, and My Bookings names its room', async () => {
  // Replaces the schedule's former "Your next booking" panel, which named the room and
  // switched to it: every room is now on screen, and the upcoming list lives on My Bookings.
  const api = createFakeApi()
  withRooms(api)
  api.addBooking({ title: 'Huddle sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '13:30'), room_id: HUDDLE_ROOM.id })
  const { user } = renderApp('/')
  await scheduleLoaded()

  const block = await column('Huddle Room').findByRole('button', { name: 'Huddle sync, 13:00 to 13:30, your booking. Show details' })
  expect(block).toHaveTextContent('Yours')
  expect(column('Meeting Room').queryByRole('button', { name: /Huddle sync/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Your next booking' })).not.toBeInTheDocument()

  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'My Bookings' }))
  const row = await screen.findByRole('button', { name: /Huddle sync/ })
  await waitFor(() => expect(row).toHaveTextContent('Huddle Room'))
})
