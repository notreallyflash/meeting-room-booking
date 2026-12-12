import { act, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, onTestFinished, test, vi } from 'vitest'
import { at, MEETING_ROOM, createFakeApi, HQ_ROOM, HUDDLE_ROOM, LAYLA, OMAR, TODAY, type FakeApi } from './fakeApi'
import { dialogsRestoreFocusAsBrowsersDo } from './browserBehaviour'
import { renderApp } from './renderApp'

/**
 * The Room Schedule's views (Day, Week, phone) and the parts of the calendar that are
 * new in the Atrium design: the room details popover, the room picker, keyboard
 * movement between free slots, ownership and ended bookings, and booking from a slot.
 */

const SUNDAY = 'Sunday 6 December 2026'
const WEEK = ['Sun 6', 'Mon 7', 'Tue 8', 'Wed 9', 'Thu 10', 'Fri 11', 'Sat 12']
const WEEK_DAYS = ['2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-12']

/** For tests that render a week of slots, or several rooms over several steps: slower than most on a loaded machine. */
const SLOW = 15_000

/** Three active rooms. By name: Classroom (the HQ room), Huddle Room, Meeting Room. */
function withRooms(api: FakeApi) {
  api.state.rooms.push({ ...MEETING_ROOM }, { ...HUDDLE_ROOM })
}

function location() {
  return screen.getByTestId('location').textContent
}

async function scheduleLoaded() {
  await screen.findByRole('list', { name: 'Legend' })
}

/** [room_id, date] of every schedule request, in order. */
function scheduleRequests(api: FakeApi): [string | null, string | null][] {
  return api.callsTo('GET', '/availability').map((call) => {
    const query = new URLSearchParams(call.query)
    return [query.get('room_id'), query.get('date')]
  })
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

/** Every free-slot button on the calendar. */
function slots(): HTMLElement[] {
  return screen.queryAllByRole('button', { name: /^Book .+ from \d\d:\d\d, / })
}

// --- Week view --------------------------------------------------------------------------

describe('Week view', () => {
  /** Pretend the time line of every block is `need` px wide in a `have` px column (jsdom has no layout). */
  function timeLinesMeasure(need: number, have: number) {
    const isTimeLine = (element: Element) => !!element.querySelector(':scope > [data-range]')
    const scroll = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function (this: HTMLElement) {
      return isTimeLine(this) ? need : 0
    })
    const client = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function (this: HTMLElement) {
      return isTimeLine(this) ? have : 0
    })
    onTestFinished(() => {
      scroll.mockRestore()
      client.mockRestore()
    })
  }

  async function planningBlock() {
    const api = createFakeApi()
    api.addBooking({ title: 'Planning', start_at: at('2026-12-08', '10:00'), end_at: at('2026-12-08', '11:00'), mine: false })
    renderApp('/?view=week')
    await scheduleLoaded()
    const block = screen.getByRole('button', { name: /^Planning, 10:00 to 11:00, / })
    return { range: block.querySelector<HTMLElement>('[data-range]')!, start: block.querySelector<HTMLElement>('[data-range-start]')! }
  }

  test('a time range too wide for its column shows the start time whole, never a cut range', { timeout: SLOW }, async () => {
    timeLinesMeasure(71, 69) // as measured: "10:00 – 11:00" in a 768px-wide Week view
    const { range, start } = await planningBlock()

    expect(range).not.toBeVisible()
    expect(start).toBeVisible()
    expect(start).toHaveTextContent(/^10:00$/)
  })

  test('a time range that fits is shown whole', { timeout: SLOW }, async () => {
    timeLinesMeasure(71, 160)
    const { range, start } = await planningBlock()

    expect(range).toBeVisible()
    expect(range).toHaveTextContent(/^10:00 – 11:00$/)
    expect(start).not.toBeVisible()
  })

  test('shows the selected room on each day of the week, Sunday to Saturday, one request per day', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    api.addBooking({ title: 'Planning', start_at: at('2026-12-08', '10:00'), end_at: at('2026-12-08', '11:00'), mine: false })
    renderApp('/?view=week')
    await scheduleLoaded()

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('6 – 12 December 2026')
    expect(screen.getByRole('button', { name: 'Week' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Day' })).toHaveAttribute('aria-pressed', 'false')
    const calendar = within(screen.getByRole('region', { name: 'Classroom, week of 6 – 12 December 2026' }))
    expect(calendar.getAllByRole('group').map((group) => group.getAttribute('aria-label'))).toEqual([
      'Classroom, Sun 6 December',
      'Classroom, Mon 7 December',
      'Classroom, Tue 8 December',
      'Classroom, Wed 9 December',
      'Classroom, Thu 10 December',
      'Classroom, Fri 11 December',
      'Classroom, Sat 12 December',
    ])
    expect(scheduleRequests(api)).toEqual(WEEK_DAYS.map((day) => [HQ_ROOM.id, day]))

    // Day headings: today is marked; other days say how many bookings they have.
    for (const day of WEEK) expect(calendar.getByText(day)).toBeInTheDocument()
    const today = calendar.getByText('Sun 6').parentElement!
    expect(today).toHaveAttribute('aria-current', 'date')
    expect(today).toHaveTextContent('Today')
    expect(calendar.getByText('Tue 8').parentElement).toHaveTextContent('1 booking')
    expect(calendar.getByText('Tue 8').parentElement).not.toHaveAttribute('aria-current')
    expect(calendar.getByText('Mon 7').parentElement).toHaveTextContent('No bookings')
    // Each day is a heading under the week's h1, named with its full date.
    expect(calendar.getAllByRole('heading', { level: 2 }).map((heading) => heading.getAttribute('aria-label'))).toEqual([
      'Sunday 6 December 2026',
      'Monday 7 December 2026',
      'Tuesday 8 December 2026',
      'Wednesday 9 December 2026',
      'Thursday 10 December 2026',
      'Friday 11 December 2026',
      'Saturday 12 December 2026',
    ])

    // Each column's slots and bookings carry that column's own day.
    const tuesday = within(calendar.getByRole('group', { name: 'Classroom, Tue 8 December' }))
    expect(tuesday.getByRole('button', { name: /^Planning, 10:00 to 11:00, booked by Omar Test/ })).toBeInTheDocument()
    expect(tuesday.getByRole('button', { name: 'Book Classroom from 09:00, Tuesday 8 December 2026' })).toBeInTheDocument()
    expect(tuesday.queryByRole('button', { name: /from 10:00/ })).not.toBeInTheDocument()
    const sunday = within(calendar.getByRole('group', { name: 'Classroom, Sun 6 December' }))
    expect(sunday.queryByRole('button', { name: /from 08:30/ })).not.toBeInTheDocument() // past
    expect(sunday.getByRole('button', { name: `Book Classroom from 09:00, ${SUNDAY}` })).toBeInTheDocument()
    // The single room is shown in the toolbar, as a way to change it.
    expect(screen.getByRole('button', { name: 'Room: Classroom. Change room' })).toBeInTheDocument()
  })

  test('Previous and Next week step seven days, keeping the view in the address', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    const { user } = renderApp('/?view=week')
    await scheduleLoaded()
    expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')
    expect(screen.queryByRole('button', { name: 'Next day' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next week' }))
    expect(await screen.findByRole('heading', { level: 1, name: '13 – 19 December 2026' })).toBeInTheDocument()
    expect(location()).toBe('/?date=2026-12-13&view=week')
    expect(screen.getByRole('button', { name: 'Today' })).not.toHaveAttribute('aria-current')
    await scheduleLoaded()
    expect(scheduleRequests(api).map(([, day]) => day)).toEqual(
      expect.arrayContaining(['2026-12-13', '2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18', '2026-12-19']),
    )

    await user.click(screen.getByRole('button', { name: 'Previous week' }))
    await user.click(screen.getByRole('button', { name: 'Previous week' }))
    expect(await screen.findByRole('heading', { level: 1, name: '29 November – 5 December 2026' })).toBeInTheDocument()
    expect(location()).toBe('/?date=2026-11-29&view=week')
    await scheduleLoaded()
    // A past week can be viewed, not booked.
    expect(screen.getByText('Sun 29').parentElement).toHaveTextContent('Past')
    expect(slots()).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Book a room' })).toBeDisabled()
  })

  test('Today returns to this week, keeping the room and the view', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp(`/?date=2026-12-20&room=${HUDDLE_ROOM.id}&view=week`)
    await scheduleLoaded()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('20 – 26 December 2026')
    const todayButton = screen.getByRole('button', { name: 'Today' })
    expect(todayButton).toBeEnabled()
    expect(todayButton).not.toHaveAttribute('aria-current')

    await user.click(todayButton)

    expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}&view=week`)
    expect(await screen.findByRole('heading', { level: 1, name: '6 – 12 December 2026' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Huddle Room. Change room' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')
  })

  test('another day in this week still marks Today as current', async () => {
    createFakeApi()
    renderApp('/?date=2026-12-09&view=week')
    await scheduleLoaded()

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('6 – 12 December 2026')
    expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')
  })

  test('the room button opens the room picker, and choosing a room shows its week', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    api.addBooking({ title: 'Huddle stand-up', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '10:30'), room_id: HUDDLE_ROOM.id, mine: false })
    const { user } = renderApp('/?view=week')
    await scheduleLoaded()
    const roomButton = screen.getByRole('button', { name: 'Room: Classroom. Change room' })
    expect(roomButton).toHaveAttribute('aria-haspopup', 'dialog')
    expect(screen.queryByRole('button', { name: /Huddle stand-up/ })).not.toBeInTheDocument()

    await user.click(roomButton)
    const picker = within(await screen.findByRole('dialog', { name: 'Choose a room' }))
    const radios = picker.getAllByRole('radio')
    expect(radios.map((radio) => radio.getAttribute('value'))).toEqual([HQ_ROOM.id, HUDDLE_ROOM.id, MEETING_ROOM.id])
    expect(picker.getByRole('radio', { name: /^Classroom/ })).toBeChecked()
    expect(picker.getByRole('radio', { name: /^Classroom/ })).toHaveFocus()

    await user.click(picker.getByRole('radio', { name: /^Huddle Room/ }))
    expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}&view=week`)
    expect(picker.getByRole('radio', { name: /^Huddle Room/ })).toBeChecked()

    await user.click(picker.getByRole('button', { name: 'Show this room' }))
    expect(screen.queryByRole('dialog', { name: 'Choose a room' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Huddle Room. Change room' })).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: 'Huddle Room, week of 6 – 12 December 2026' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /Huddle stand-up/ })).toBeInTheDocument()
    expect(scheduleRequests(api).filter(([room]) => room === HUDDLE_ROOM.id)).toHaveLength(7)
  })

  test('the Day and Week toggle switches views and keeps the date', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp('/?date=2026-12-09')
    await scheduleLoaded()
    expect(screen.getByRole('button', { name: 'Day' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: /Change room/ })).not.toBeInTheDocument() // Day view shows every room

    await user.click(screen.getByRole('button', { name: 'Week' }))
    expect(location()).toBe('/?date=2026-12-09&view=week')
    expect(await screen.findByRole('heading', { level: 1, name: '6 – 12 December 2026' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Classroom. Change room' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Day' }))
    expect(location()).toBe('/?date=2026-12-09')
    expect(await screen.findByRole('heading', { level: 1, name: 'Wednesday 9 December 2026' })).toBeInTheDocument()
  })
})

// --- Today ----------------------------------------------------------------------------

describe('Today', () => {
  test('is marked as current on today, and is never disabled', async () => {
    createFakeApi()
    const { user } = renderApp('/')
    await scheduleLoaded()
    const todayButton = screen.getByRole('button', { name: 'Today' })
    expect(todayButton).toHaveAttribute('aria-current', 'date')
    expect(todayButton).toBeEnabled()

    // Pressing it on today keeps today (it only brings the current time into view).
    await user.click(todayButton)
    expect(location()).toBe('/')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(SUNDAY)
    expect(screen.getByRole('button', { name: 'Today' })).toBeEnabled()
  })

  test('from another day it returns to today, keeping the room', async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp(`/?date=2026-12-09&room=${HUDDLE_ROOM.id}`)
    await scheduleLoaded()
    expect(screen.getByRole('button', { name: 'Today' })).not.toHaveAttribute('aria-current')

    await user.click(screen.getByRole('button', { name: 'Today' }))

    expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}`)
    expect(await screen.findByRole('heading', { level: 1, name: SUNDAY })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')
  })

  test('on a phone it is marked the same way and returns to today', async () => {
    onPhone()
    createFakeApi()
    const { user } = renderApp('/?date=2026-12-09')
    await screen.findByRole('heading', { name: 'Schedule' })
    const dates = within(screen.getByRole('group', { name: 'Change date' }))
    expect(dates.getByRole('button', { name: 'Today' })).not.toHaveAttribute('aria-current')

    await user.click(dates.getByRole('button', { name: 'Today' }))

    expect(location()).toBe('/')
    expect(dates.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-current', 'date')
    expect(dates.getByRole('button', { name: 'Today' })).toBeEnabled()
  })
})

// --- Room details popover ----------------------------------------------------------------

describe('room details popover', () => {
  test('opens from the keyboard, takes focus, and Escape closes it and returns focus', async () => {
    createFakeApi()
    const { user } = renderApp('/')
    await scheduleLoaded()
    const trigger = screen.getByRole('button', { name: 'Classroom details' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger).toHaveAttribute('aria-haspopup', 'dialog')

    act(() => trigger.focus())
    await user.keyboard('{Enter}')

    const popover = await screen.findByRole('dialog', { name: 'Classroom' })
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(popover).toHaveFocus()
    const details = within(popover)
    expect(details.getByText('Capacity not listed')).toBeInTheDocument() // never an invented number
    expect(details.getByText('No amenities listed')).toBeInTheDocument()
    expect(details.queryByRole('list', { name: 'Amenities' })).not.toBeInTheDocument()

    await user.keyboard('{Escape}')

    expect(screen.queryByRole('dialog', { name: 'Classroom' })).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
  })

  test('shows the room’s capacity, description and amenities; Close returns focus', async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp('/')
    await scheduleLoaded()
    const trigger = screen.getByRole('button', { name: 'Meeting Room details' })

    await user.click(trigger)

    const details = within(await screen.findByRole('dialog', { name: 'Meeting Room' }))
    expect(details.getByText('Up to 10 people')).toBeInTheDocument()
    expect(details.getByText(MEETING_ROOM.description!)).toBeInTheDocument()
    expect(within(details.getByRole('list', { name: 'Amenities' })).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Display',
      'Speakerphone',
      'Video conferencing',
      'Wheelchair accessible',
    ])

    await user.click(details.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog', { name: 'Meeting Room' })).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  test('Book opens the booking dialog on that room', async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp('/')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: 'Huddle Room details' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Huddle Room' })).getByRole('button', { name: 'Book' }))

    const dialog = within(await screen.findByRole('dialog', { name: 'Book Huddle Room' }))
    expect(screen.queryByRole('dialog', { name: 'Huddle Room' })).not.toBeInTheDocument()
    expect(dialog.getByLabelText('Room')).toHaveDisplayValue('Huddle Room (up to 4 people)')
    expect(dialog.getByLabelText('Date')).toHaveValue(TODAY)
  })

  test('Show week opens the Week view of that room', async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp('/?date=2026-12-09')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: 'Classroom details' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Classroom' })).getByRole('button', { name: 'Show week' }))

    expect(location()).toBe(`/?date=2026-12-09&room=${HQ_ROOM.id}&view=week`)
    expect(await screen.findByRole('region', { name: 'Classroom, week of 6 – 12 December 2026' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Classroom. Change room' })).toBeInTheDocument()
  })
})

// --- Phone layout -------------------------------------------------------------------------

describe('phone layout', () => {
  test('shows one room’s day, and the room picker changes the room and the address', async () => {
    onPhone()
    const api = createFakeApi()
    withRooms(api)
    api.addBooking({ title: 'Huddle stand-up', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '10:30'), room_id: HUDDLE_ROOM.id, mine: false })
    const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)

    const schedule = within(await screen.findByRole('region', { name: 'Room schedule' }))
    await schedule.findByRole('heading', { name: "Today's schedule" })
    expect(screen.queryByRole('region', { name: 'Room calendar' })).not.toBeInTheDocument()
    const heading = screen.getByRole('heading', { level: 1 })
    expect(heading).toHaveTextContent('Sun 6 Dec 2026')
    expect(heading).toHaveAccessibleName(SUNDAY)
    expect(schedule.getByText('Kuwait time · 30-minute slots')).toBeInTheDocument()
    expect(schedule.getByText('Free until 18:00')).toBeInTheDocument()
    expect(scheduleRequests(api)).toEqual([[MEETING_ROOM.id, TODAY]])
    // Room details: description and amenities.
    expect(schedule.getByRole('heading', { name: 'Room details' })).toBeInTheDocument()
    expect(schedule.getByText(MEETING_ROOM.description!)).toBeInTheDocument()
    expect(schedule.getByRole('list', { name: 'Amenities' })).toHaveTextContent('Video conferencing')

    const roomButton = schedule.getByRole('button', { name: 'Room: Meeting Room, up to 10 people. Change room' })
    await user.click(roomButton)
    const picker = within(await screen.findByRole('dialog', { name: 'Choose a room' }))
    expect(picker.getAllByRole('radio')).toHaveLength(3)
    expect(picker.getByRole('radio', { name: /^Meeting Room/ })).toBeChecked()
    expect(picker.getByRole('radio', { name: /^Meeting Room/ })).toHaveFocus()
    expect(picker.getByRole('radio', { name: /^Classroom/ })).toHaveAccessibleName(/Capacity not listed/)

    await user.click(picker.getByRole('radio', { name: /^Huddle Room/ }))
    // Chosen at once, while the dialog is still open.
    expect(location()).toBe(`/?room=${HUDDLE_ROOM.id}`)
    expect(picker.getByRole('radio', { name: /^Huddle Room/ })).toBeChecked()

    await user.click(picker.getByRole('button', { name: 'Show this room' }))
    expect(screen.queryByRole('dialog', { name: 'Choose a room' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Huddle Room, up to 4 people. Change room' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /Huddle stand-up/ })).toBeInTheDocument()
    expect(scheduleRequests(api)).toEqual([
      [MEETING_ROOM.id, TODAY],
      [HUDDLE_ROOM.id, TODAY],
    ])
  })

  // KNOWN FAILURE (application bug, reported): the picker relies on the native <dialog> to
  // return focus, but Dialog closes it only in an effect cleanup, after React has already
  // removed it from the document. By then focus has fallen to <body> and the dialog is no
  // longer modal, so a browser does not restore focus either. See test-changes.md.
  test('closing the room picker returns focus to the room button', async () => {
    onPhone()
    dialogsRestoreFocusAsBrowsersDo()
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp(`/?room=${MEETING_ROOM.id}`)

    await user.click(await screen.findByRole('button', { name: 'Room: Meeting Room, up to 10 people. Change room' }))
    const picker = within(await screen.findByRole('dialog', { name: 'Choose a room' }))
    await user.click(picker.getByRole('radio', { name: /^Huddle Room/ }))
    await user.click(picker.getByRole('button', { name: 'Show this room' }))

    expect(screen.queryByRole('dialog', { name: 'Choose a room' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Huddle Room, up to 4 people. Change room' })).toHaveFocus()
  })

  test('never shows the Week view, even from a Week link', async () => {
    onPhone()
    const api = createFakeApi()
    renderApp('/?view=week')

    await screen.findByRole('heading', { name: "Today's schedule" })
    expect(screen.queryByRole('button', { name: 'Week' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: /week of/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Room: Classroom, capacity not listed. Change room' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous day' })).toBeInTheDocument()
    expect(scheduleRequests(api)).toEqual([[HQ_ROOM.id, TODAY]])
  })

  test('the agenda lists the day in order, with what has ended behind "Show earlier today"', async () => {
    onPhone()
    const api = createFakeApi()
    api.addBooking({ title: 'Early call', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: false })
    api.addBooking({ title: 'Budget review', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '11:00'), mine: false })
    api.addBooking({ title: 'Team sync', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
    const { user } = renderApp('/')

    await screen.findByRole('heading', { name: "Today's schedule" })
    // The free time under way starts now (09:00), not when the early call ended (08:30).
    expect(screen.getByText('09:00 – 10:00')).toBeInTheDocument()
    expect(screen.getByText('Available now')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Budget review, 10:00 to 11:00, booked by Omar Test. Show details' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Team sync, 13:00 to 14:00, your booking. Show details' })).toHaveTextContent('Your booking')
    expect(screen.queryByRole('button', { name: /Early call/ })).not.toBeInTheDocument()

    const earlier = screen.getByRole('button', { name: 'Show earlier today · 1 item' })
    expect(earlier).toHaveAttribute('aria-expanded', 'false')
    await user.click(earlier)

    expect(screen.getByRole('button', { name: 'Early call, 08:00 to 08:30, booked by Omar Test, ended. Show details' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Hide earlier today' })).toHaveAttribute('aria-expanded', 'true')
  })

  test('a booking in progress is marked as such, in the agenda and the status line', async () => {
    onPhone()
    const api = createFakeApi()
    api.addBooking({ title: 'Stand-up', start_at: at(TODAY, '08:30'), end_at: at(TODAY, '09:30') })
    renderApp('/')

    const live = await screen.findByRole('button', { name: 'Stand-up, 08:30 to 09:30, your booking, in progress. Show details' })
    expect(live).toHaveTextContent('In progress')
    expect(screen.getByText('Booked until 09:30 · yours')).toBeInTheDocument()
  })

  test('another day shows its schedule with plain "Available" rows', async () => {
    onPhone()
    createFakeApi()
    renderApp('/?date=2026-12-08')

    expect(await screen.findByRole('heading', { name: 'Schedule' })).toBeInTheDocument()
    expect(screen.getByText('08:00 – 18:00')).toBeInTheDocument()
    expect(screen.getByText('Available')).toBeInTheDocument()
    expect(screen.queryByText(/Show earlier today/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Book this room' })).toBeEnabled()
  })

  test('booking from an available time confirms without naming the room on screen', async () => {
    onPhone()
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp(`/?room=${HUDDLE_ROOM.id}`)

    const times = within(await screen.findByRole('list', { name: 'Available times' }))
    await user.click(times.getByRole('button', { name: 'Book Huddle Room from 11:00' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Book Huddle Room' }))
    await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00'))
    await user.type(dialog.getByLabelText('Title'), 'Stand-up')
    await user.click(dialog.getByRole('button', { name: 'Book room' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Booked: Stand-up, Sun 6 Dec 2026, 11:00 – 12:00.')
    expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({ room_id: HUDDLE_ROOM.id })
  })
})

// --- Keyboard movement between free slots --------------------------------------------------

describe('calendar keyboard navigation', () => {
  function slotNamed(room: string, time: string) {
    return screen.getByRole('button', { name: `Book ${room} from ${time}, ${SUNDAY}` })
  }

  test('the free slots are one Tab stop, and the arrow keys move within and across rooms', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    // Huddle Room (the middle column) is booked until 10:00; the other rooms are free all day.
    api.addBooking({ title: 'Huddle meeting', start_at: at(TODAY, '09:00'), end_at: at(TODAY, '10:00'), room_id: HUDDLE_ROOM.id, mine: false })
    const { user } = renderApp('/')
    await scheduleLoaded()

    const tabbable = () => slots().filter((slot) => slot.tabIndex === 0)
    expect(tabbable()).toEqual([slotNamed('Classroom', '09:00')]) // the first slot of the first room
    expect(slots().filter((slot) => slot.tabIndex === -1)).toHaveLength(slots().length - 1)

    act(() => slotNamed('Classroom', '09:00').focus())
    await user.keyboard('{ArrowDown}')
    expect(slotNamed('Classroom', '09:30')).toHaveFocus()
    expect(tabbable()).toEqual([slotNamed('Classroom', '09:30')])

    await user.keyboard('{ArrowUp}')
    expect(slotNamed('Classroom', '09:00')).toHaveFocus()
    await user.keyboard('{ArrowUp}') // nothing earlier: stays
    expect(slotNamed('Classroom', '09:00')).toHaveFocus()

    // Right: the nearest slot at or after the same time in the next room.
    await user.keyboard('{ArrowRight}')
    expect(slotNamed('Huddle Room', '10:00')).toHaveFocus()
    expect(tabbable()).toEqual([slotNamed('Huddle Room', '10:00')])

    await user.keyboard('{ArrowRight}')
    expect(slotNamed('Meeting Room', '10:00')).toHaveFocus()
    await user.keyboard('{ArrowRight}') // the last room: stays
    expect(slotNamed('Meeting Room', '10:00')).toHaveFocus()

    await user.keyboard('{ArrowLeft}')
    expect(slotNamed('Huddle Room', '10:00')).toHaveFocus()
    await user.keyboard('{ArrowLeft}')
    expect(slotNamed('Classroom', '10:00')).toHaveFocus()

    // Enter books the focused slot.
    await user.keyboard('{Enter}')
    const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
    await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('10:00'))
  })

  test('a room with nothing left to book is skipped', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    api.addBooking({ title: 'Huddle all day', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '18:00'), room_id: HUDDLE_ROOM.id, mine: false })
    const { user } = renderApp('/')
    await scheduleLoaded()

    act(() => slotNamed('Classroom', '11:00').focus())
    await user.keyboard('{ArrowRight}')
    expect(slotNamed('Meeting Room', '11:00')).toHaveFocus()
    await user.keyboard('{ArrowLeft}')
    expect(slotNamed('Classroom', '11:00')).toHaveFocus()
  })
})

// --- Ownership and ended bookings -------------------------------------------------------

describe('bookings on the calendar', () => {
  test('"Yours" comes only from the server’s is_mine, never from the booker’s name', async () => {
    const api = createFakeApi()
    // Omar's booking under a display name that matches the signed-in employee's.
    api.addBooking({ title: 'Namesake meeting', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '11:00'), mine: false, booked_by: LAYLA.full_name })
    // Layla's own booking under another display name.
    api.addBooking({ title: 'My planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), mine: true, booked_by: OMAR.full_name })
    renderApp('/')

    const namesake = await screen.findByRole('button', { name: 'Namesake meeting, 10:00 to 11:00, booked by Layla Test. Show details' })
    expect(namesake).not.toHaveTextContent('Yours')
    expect(namesake).toHaveTextContent('Layla Test')

    const mine = screen.getByRole('button', { name: 'My planning, 13:00 to 14:00, your booking. Show details' })
    expect(mine).toHaveTextContent('Yours')
    expect(mine).not.toHaveTextContent('Omar Test')
  })

  test('a booking that has ended is tagged "Ended"; one in progress is not', async () => {
    const api = createFakeApi()
    api.addBooking({ title: 'Early call', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '09:00'), mine: false }) // ends exactly now
    api.addBooking({ title: 'My stand-up', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: true, room_id: MEETING_ROOM.id })
    api.addBooking({ title: 'Running review', start_at: at(TODAY, '09:00'), end_at: at(TODAY, '09:30'), mine: true })
    withRooms(api)
    renderApp('/')

    const ended = await screen.findByRole('button', { name: 'Early call, 08:00 to 09:00, booked by Omar Test, ended. Show details' })
    expect(ended).toHaveTextContent('Ended')
    expect(ended).not.toHaveTextContent('Yours')

    const myEnded = screen.getByRole('button', { name: 'My stand-up, 08:00 to 08:30, your booking, ended. Show details' })
    expect(myEnded).toHaveTextContent('Ended')
    expect(myEnded).toHaveTextContent('Yours')

    const running = screen.getByRole('button', { name: 'Running review, 09:00 to 09:30, your booking. Show details' })
    expect(running).not.toHaveTextContent('Ended')
    // The room in use by you says so in its heading.
    expect(within(screen.getByRole('heading', { level: 2, name: 'Classroom' }).parentElement!).getByText('Booked until 09:30 · yours')).toBeInTheDocument()
  })

  test('clicking a booking opens its details', async () => {
    const api = createFakeApi()
    withRooms(api)
    api.addBooking({ title: 'Board meeting', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), room_id: MEETING_ROOM.id, mine: false })
    const { user } = renderApp('/')

    await user.click(await screen.findByRole('button', { name: /^Board meeting, 13:00 to 14:00/ }))

    const dialog = within(await screen.findByRole('dialog', { name: 'Board meeting' }))
    expect(dialog.getByText('Omar Test')).toBeInTheDocument()
    expect(dialog.getByText('Room').nextSibling).toHaveTextContent('Meeting Room')
  })
})

// --- Booking from a slot ---------------------------------------------------------------

describe('booking from a free slot', () => {
  test('submits that room and start to the bookings endpoint, and the calendar refreshes', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    withRooms(api)
    const { user } = renderApp('/')
    await scheduleLoaded()
    const before = api.callsTo('GET', '/availability').length

    await user.click(screen.getByRole('button', { name: `Book Huddle Room from 11:00, ${SUNDAY}` }))

    const dialog = within(await screen.findByRole('dialog', { name: 'Book Huddle Room' }))
    expect(dialog.getByLabelText('Date')).toHaveValue(TODAY)
    await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00'))
    expect(dialog.getByLabelText('End')).toHaveDisplayValue('12:00 (1 h)')
    await user.type(dialog.getByLabelText('Title'), 'Planning')
    await user.click(dialog.getByRole('button', { name: 'Book room' }))

    // Several rooms are on screen, so the confirmation names the room.
    expect(await screen.findByRole('status')).toHaveTextContent('Booked in Huddle Room: Planning, Sun 6 Dec 2026, 11:00 – 12:00.')
    const [request] = api.callsTo('POST', '/bookings')
    expect(request.body).toEqual({
      title: 'Planning',
      description: null,
      start_at: '2026-12-06T08:00:00.000Z', // 11:00 in Kuwait
      end_at: '2026-12-06T09:00:00.000Z',
      room_id: HUDDLE_ROOM.id,
    })

    const huddle = within(screen.getByRole('group', { name: 'Huddle Room' }))
    expect(await huddle.findByRole('button', { name: 'Planning, 11:00 to 12:00, your booking. Show details' })).toHaveTextContent('Yours')
    expect(huddle.queryByRole('button', { name: `Book Huddle Room from 11:00, ${SUNDAY}` })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: `Book Meeting Room from 11:00, ${SUNDAY}` })).toBeInTheDocument() // other rooms unchanged
    expect(api.callsTo('GET', '/availability').length).toBeGreaterThan(before)
  })

  test('in the Week view, a slot books that column’s day, and the confirmation needs no room name', { timeout: SLOW }, async () => {
    const api = createFakeApi()
    const { user } = renderApp('/?view=week')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: 'Book Classroom from 10:00, Tuesday 8 December 2026' }))

    const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
    expect(dialog.getByLabelText('Date')).toHaveValue('2026-12-08')
    await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('10:00'))
    await user.type(dialog.getByLabelText('Title'), 'Review')
    await user.click(dialog.getByRole('button', { name: 'Book room' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Booked: Review, Tue 8 Dec 2026, 10:00 – 11:00.')
    expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({
      start_at: '2026-12-08T07:00:00.000Z',
      end_at: '2026-12-08T08:00:00.000Z',
      room_id: HQ_ROOM.id,
    })
    const tuesday = within(screen.getByRole('group', { name: 'Classroom, Tue 8 December' }))
    expect(await tuesday.findByRole('button', { name: /^Review, 10:00 to 11:00, your booking/ })).toBeInTheDocument()
    expect(screen.getByText('Tue 8').parentElement).toHaveTextContent('1 booking')
  })
})
