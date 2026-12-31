import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, onTestFinished, test, vi } from 'vitest'
import { App } from '../App'
import { clearSessionExpired } from '../auth/sessionExpiry'
import { createAppQueryClient } from '../queryClient'
import {
  controllableClockTick,
  dialogsRestoreFocusAsBrowsersDo,
  fontsStillLoading,
  mediaMatches,
  pageScrolls,
} from './browserBehaviour'
import {
  at,
  MEETING_ROOM,
  createFakeApi,
  HQ_ROOM,
  NOW,
  OMAR,
  sessionChangedElsewhere,
  TODAY,
  type FakeApi,
} from './fakeApi'
import { renderApp } from './renderApp'

/**
 * Regressions found in the independent review of the room calendar (Stage 3): scroll kept
 * across a session re-check, focus when a dialog's opener is gone, booking from the Week
 * view, the opening position, Today, keys of the outside-hours list, and the phone layout.
 */

const SUNDAY = 'Sunday 6 December 2026'
const SLOW = 15_000

async function scheduleLoaded() {
  await screen.findByRole('list', { name: 'Legend' })
}

/** Lets fonts.ready, a frame and pending renders run. */
async function settle(ms = 60) {
  await act(() => new Promise((resolve) => setTimeout(resolve, ms)))
}

function leaveAndReturn() {
  act(() => {
    window.dispatchEvent(new Event('blur'))
    window.dispatchEvent(new Event('focus'))
  })
}

/** The last item of a list (the app's TypeScript library predates Array.prototype.at). */
function last<T>(items: T[]): T {
  return items[items.length - 1]
}

function location() {
  return screen.getByTestId('location').textContent
}

// --- H1: a session re-check keeps the employee's place ---------------------------------------

describe('coming back to the tab', () => {
  test('the calendar is hidden while the session is re-checked, then shown at exactly the same scroll position', async () => {
    const api = createFakeApi()
    api.addBooking({ title: 'Private review', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), mine: false })
    const page = pageScrolls()
    renderApp('/')
    await scheduleLoaded()
    await settle()
    page.scrollByUser(437)

    const releaseIdentity = api.hold('GET', '/auth/me')
    sessionChangedElsewhere() // someone signed in or out in another tab: the pages are hidden meanwhile
    leaveAndReturn()
    expect(await screen.findByText('Loading…')).toBeInTheDocument()
    // The browser resets the scroll when the hidden page shrinks (jsdom does not, so it is modelled).
    page.browserClamps(0)

    // Nothing of the protected page is exposed meanwhile: not visible, not focusable, not in the tree.
    const booking = screen.getByRole('button', { name: /^Private review, /, hidden: true })
    expect(booking).not.toBeVisible()
    expect(screen.queryByRole('button', { name: /^Private review, / })).toBeNull()
    expect(booking.closest('[inert]')).not.toBeNull()
    expect(booking.closest('[hidden]')).not.toBeNull()

    const calls = page.calls.length
    releaseIdentity()
    await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument())
    expect(page.y).toBe(437)
    expect(page.calls.slice(calls)).toEqual([{ top: 437, behavior: 'instant' }])
    expect(screen.getByRole('button', { name: /^Private review, / })).toBeVisible()
  })

  test('another employee signed in meanwhile never gets the previous scroll position', async () => {
    const api = createFakeApi()
    const page = pageScrolls()
    renderApp('/')
    await scheduleLoaded()
    await settle()
    page.scrollByUser(437)

    const releaseIdentity = api.hold('GET', '/auth/me')
    api.switchEmployeeElsewhere(OMAR)
    leaveAndReturn()
    await screen.findByText('Loading…')
    page.browserClamps(0)
    releaseIdentity()
    await waitFor(() => expect(within(screen.getByRole('banner')).getByText(OMAR.full_name)).toBeInTheDocument())
    await settle()
    expect(page.calls.map((call) => call.top)).not.toContain(437)
  })

  test('an expired session still signs out, and the scroll position is not restored', async () => {
    const api = createFakeApi()
    const page = pageScrolls()
    renderApp('/')
    await scheduleLoaded()
    await settle()
    page.scrollByUser(437)

    api.expireSession()
    leaveAndReturn()
    await waitFor(() => expect(location()).toBe('/login'))
    page.browserClamps(0)
    await settle()
    expect(page.calls.map((call) => call.top)).not.toContain(437)
    expect(screen.queryByRole('list', { name: 'Legend' })).toBeNull()
  })
})

// --- M1: focus when the element that opened a dialog is gone ----------------------------------

describe('focus after a dialog closes, when its opener is gone', () => {
  test('booking a slot moves focus to the new booking', { timeout: SLOW }, async () => {
    dialogsRestoreFocusAsBrowsersDo()
    createFakeApi()
    const { user } = renderApp('/')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: `Book Classroom from 11:00, ${SUNDAY}` }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
    await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00'))
    await user.type(dialog.getByLabelText('Title'), 'Planning')
    await user.click(dialog.getByRole('button', { name: 'Book room' }))

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Planning, 11:00 to 12:00, your booking. Show details' })).toHaveFocus(),
    )
  })

  test('cancelling moves focus to the free slot where the booking was', { timeout: SLOW }, async () => {
    dialogsRestoreFocusAsBrowsersDo()
    const api = createFakeApi()
    api.addBooking({ title: 'Retro', start_at: at(TODAY, '14:00'), end_at: at(TODAY, '15:00') })
    const { user } = renderApp('/')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: /^Retro, 14:00 to 15:00, your booking/ }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
    await user.click(dialog.getByRole('button', { name: 'Yes, cancel booking' }))

    await waitFor(() => expect(screen.getByRole('button', { name: `Book Classroom from 14:00, ${SUNDAY}` })).toHaveFocus())
    expect(document.body).not.toHaveFocus()
  })

  test('closing the form opened from the room details popover returns focus to the details button', async () => {
    dialogsRestoreFocusAsBrowsersDo()
    createFakeApi()
    const { user } = renderApp('/')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: 'Classroom details' }))
    await user.click(within(await screen.findByRole('dialog', { name: 'Classroom' })).getByRole('button', { name: 'Book' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
    await user.click(dialog.getByRole('button', { name: 'Close' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Classroom details' })).toHaveFocus())
  })

  test('Show week moves focus to the Week view’s room button', async () => {
    createFakeApi()
    const { user } = renderApp('/')
    await scheduleLoaded()

    await user.click(screen.getByRole('button', { name: 'Classroom details' }))
    await user.click(within(await screen.findByRole('dialog', { name: 'Classroom' })).getByRole('button', { name: 'Show week' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Room: Classroom. Change room' })).toHaveFocus())
    expect(location()).toBe(`/?room=${HQ_ROOM.id}&view=week`)
  })

  test('a focused slot whose time passes hands focus to the next slot in its column', async () => {
    const tick = controllableClockTick()
    createFakeApi()
    renderApp('/')
    await scheduleLoaded()
    const first = screen.getByRole('button', { name: `Book Classroom from 09:00, ${SUNDAY}` })
    act(() => first.focus())

    act(() => tick.tick(31 * 60_000)) // 09:31: the 09:00 slot can no longer be booked
    await waitFor(() => expect(screen.getByRole('button', { name: `Book Classroom from 10:00, ${SUNDAY}` })).toHaveFocus())
    expect(screen.queryByRole('button', { name: `Book Classroom from 09:00, ${SUNDAY}` })).toBeNull()
  })
})

// --- M2: Book a room in the Week view -------------------------------------------------------------

describe('Book a room in the Week view', () => {
  test('is enabled when the week still has time ahead, even if the date in the address has passed', async () => {
    createFakeApi()
    const { user } = renderApp('/?date=2026-12-06&view=week')
    vi.setSystemTime(new Date('2026-12-07T09:00:00+03:00')) // Monday: Sunday 6 has passed
    await scheduleLoaded()

    const book = screen.getByRole('button', { name: 'Book a room' })
    expect(book).toBeEnabled()
    await user.click(book)
    // The form starts on today, never on the day that has passed; the server still checks every time.
    expect(within(await screen.findByRole('dialog')).getByLabelText('Date')).toHaveValue('2026-12-07')
  })

  test('stays disabled for a past day in the Day view and for a week that has passed', async () => {
    createFakeApi()
    const { user } = renderApp('/?date=2026-12-06')
    vi.setSystemTime(new Date('2026-12-07T09:00:00+03:00'))
    await scheduleLoaded()
    expect(screen.getByRole('button', { name: 'Book a room' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Week' }))
    await user.click(screen.getByRole('button', { name: 'Previous week' }))
    await scheduleLoaded()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('29 November – 5 December 2026')
    expect(screen.getByRole('button', { name: 'Book a room' })).toBeDisabled()
  })
})

// --- M3: the opening position ---------------------------------------------------------------------

describe('opening position', () => {
  test('waits for the fonts, is not lost to a clock tick meanwhile, and happens once', async () => {
    const tick = controllableClockTick()
    const fonts = fontsStillLoading()
    createFakeApi()
    const page = pageScrolls()
    renderApp('/')
    await scheduleLoaded()
    await settle()
    expect(page.calls).toHaveLength(0) // not before the fonts have loaded

    act(() => tick.tick()) // the half-minute tick re-renders the page meanwhile
    fonts.loaded()
    await settle()
    expect(page.calls).toHaveLength(1)

    // Later ticks and refreshes never move the page again.
    act(() => tick.tick())
    await settle()
    expect(page.calls).toHaveLength(1)
  })

  test('with the schedule already cached and React’s development double mount, the page still positions', async () => {
    createFakeApi()
    const page = pageScrolls()
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(NOW))
    clearSessionExpired()
    const user = userEvent.setup()
    render(
      <StrictMode>
        <QueryClientProvider client={createAppQueryClient()}>
          <MemoryRouter initialEntries={['/']}>
            <App />
          </MemoryRouter>
        </QueryClientProvider>
      </StrictMode>,
    )
    await scheduleLoaded()
    await settle()
    expect(page.calls).toHaveLength(1)

    await user.click(screen.getAllByRole('link', { name: 'My Bookings' })[0])
    await screen.findByRole('heading', { name: 'My Bookings', level: 1 })
    await user.click(screen.getAllByRole('link', { name: 'Room Schedule' })[0])
    await scheduleLoaded() // from the cache: ready at the first render
    await settle()
    expect(page.calls).toHaveLength(2)
  })

  test('an employee who has already scrolled is never moved by the opening position', async () => {
    const api = createFakeApi()
    const releaseSchedule = api.hold('GET', '/availability')
    const page = pageScrolls()
    renderApp('/')
    await screen.findByRole('button', { name: 'Book a room' })
    page.scrollByUser(250)
    releaseSchedule()
    await scheduleLoaded()
    await settle()
    expect(page.calls).toHaveLength(0)
    expect(page.y).toBe(250)
  })
})

// --- M4: Today uses the latest bookings ----------------------------------------------------------

describe('Today on today', () => {
  test('positions with bookings refreshed since the last render, not an older copy', async () => {
    const api = createFakeApi()
    const page = pageScrolls()
    const { user, queryClient } = renderApp('/')
    vi.setSystemTime(new Date(at(TODAY, '11:00')))
    await scheduleLoaded()
    await settle()
    // No bookings: the edge is at 10:00 (4 rows of 32px below 08:00), less 11px for its hour label.
    expect(last(page.calls)?.top).toBe(4 * 32 - 11)

    // Someone books 09:30 – 10:30; the schedule refreshes in the background.
    api.addBooking({ title: 'Walk-in', start_at: at(TODAY, '09:30'), end_at: at(TODAY, '10:30'), mine: false, booked_by: 'Omar' })
    await act(() => queryClient.invalidateQueries())
    await screen.findByRole('button', { name: /^Walk-in, 09:30 to 10:30/ })

    await user.click(screen.getByRole('button', { name: 'Today' }))
    // The edge moves up to the new booking's start (3 rows), so it is never cut.
    expect(last(page.calls)).toEqual({ top: 3 * 32 - 11, behavior: 'smooth' })
  })

  test('with reduced motion, Today jumps instead of gliding', async () => {
    mediaMatches({ reducedMotion: true })
    createFakeApi()
    const page = pageScrolls()
    const { user } = renderApp('/')
    await scheduleLoaded()
    await settle()
    await user.click(screen.getByRole('button', { name: 'Today' }))
    expect(last(page.calls)?.behavior).toBe('auto')
  })
})

// --- M5: keys of the outside-hours list ----------------------------------------------------------

test('an overnight booking outside office hours on two days of a week is listed for each, with unique keys', { timeout: SLOW }, async () => {
  const errors = vi.spyOn(console, 'error')
  onTestFinished(() => errors.mockRestore())
  const api = createFakeApi()
  api.addBooking({ title: 'Server move', start_at: at('2026-12-07', '20:00'), end_at: at('2026-12-08', '02:00'), mine: false })
  renderApp('/?view=week')
  await scheduleLoaded()

  const list = screen.getByRole('heading', { name: 'Bookings outside the regular hours' }).nextElementSibling as HTMLElement
  expect(within(list).getAllByRole('button', { name: /Server move/ })).toHaveLength(2)
  expect(errors.mock.calls.flat().join(' ')).not.toMatch(/same key/)
})

// --- Phone layout ---------------------------------------------------------------------------------

describe('phone layout', () => {
  function withTwoRooms(api: FakeApi) {
    api.state.rooms.push({ ...MEETING_ROOM })
  }

  test('"Show all times" and "Show earlier today" start collapsed again on another day or room', { timeout: SLOW }, async () => {
    mediaMatches({ phone: true })
    const api = createFakeApi()
    withTwoRooms(api)
    // Something has already ended in each room by 09:00, so each has "Show earlier today".
    api.addBooking({ title: 'Early call', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: false })
    api.addBooking({ title: 'Breakfast', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: false, room_id: MEETING_ROOM.id })
    const { user } = renderApp(`/?room=${HQ_ROOM.id}`)
    await screen.findByRole('heading', { name: "Today's schedule" })

    // 09:00 today, office hours 08:00 – 18:00: 18 times are left.
    await user.click(screen.getByRole('button', { name: 'Show all 18 times' }))
    await user.click(screen.getByRole('button', { name: /^Show earlier today/ }))
    expect(screen.getByRole('button', { name: 'Show fewer times' })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Hide earlier today' })).toHaveAttribute('aria-expanded', 'true')

    // Another room.
    await user.click(screen.getByRole('button', { name: /^Room: Classroom/ }))
    await user.click(within(await screen.findByRole('dialog', { name: 'Choose a room' })).getByRole('radio', { name: /Meeting Room/ }))
    await user.click(screen.getByRole('button', { name: 'Show this room' }))
    expect(await screen.findByRole('button', { name: /^Room: Meeting Room/ })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /^Show earlier today/ })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('button', { name: /^Show all \d+ times$/ })).toHaveAttribute('aria-expanded', 'false')

    // Another day, and back.
    await user.click(screen.getByRole('button', { name: /^Show all \d+ times$/ }))
    await user.click(screen.getByRole('button', { name: 'Next day' }))
    await screen.findByRole('heading', { name: 'Schedule' })
    expect(screen.getByRole('button', { name: /^Show all \d+ times$/ })).toHaveAttribute('aria-expanded', 'false')
  })

  test('a booking that began the evening before shows its real start, not 00:00', async () => {
    mediaMatches({ phone: true })
    const api = createFakeApi()
    api.state.hours = null // the whole day
    api.addBooking({ title: 'Night shift handover', start_at: at('2026-12-05', '22:00'), end_at: at(TODAY, '02:00'), mine: false })
    const { user } = renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    await user.click(screen.getByRole('button', { name: /^Show earlier today/ }))

    const row = screen.getByRole('button', { name: /^Night shift handover, / })
    expect(row).toHaveTextContent('Sat 5 22:00 – 02:00')
    expect(row).toHaveAccessibleName(/^Night shift handover, Saturday 5 December 2026 at 22:00 to 02:00, booked by /)
    expect(row).not.toHaveTextContent(/^00:00/)
  })

  test('Today after closing time brings the end of the day, with the current time, into view', async () => {
    mediaMatches({ phone: true })
    const tick = controllableClockTick()
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = function (this: Element, options?: ScrollIntoViewOptions | boolean) {
      scrolled(this, options)
    }
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
    })
    createFakeApi()
    const { user } = renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    act(() => tick.tick(10 * 60 * 60_000)) // 19:00, after the 18:00 close

    await user.click(screen.getByRole('button', { name: 'Today' }))
    const [element, options] = last(scrolled.mock.calls)
    expect(element).toHaveAttribute('data-agenda-now')
    expect(element).toHaveTextContent('Now 19:00')
    expect(options).toEqual({ block: 'center', behavior: 'smooth' })
  })

  test('Today on a closed day brings the top of the day into view, without motion when reduced motion is asked for', async () => {
    mediaMatches({ phone: true, reducedMotion: true })
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = function (this: Element, options?: ScrollIntoViewOptions | boolean) {
      scrolled(this, options)
    }
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
    })
    const api = createFakeApi()
    api.state.nonWorkingDays.push(TODAY)
    const { user } = renderApp('/')
    await screen.findByText(/can’t be booked on this day|can't be booked on this day/)

    await user.click(screen.getByRole('button', { name: 'Today' }))
    const [element, options] = last(scrolled.mock.calls)
    expect(element).toBe(screen.getByRole('heading', { level: 1 }))
    expect(options).toEqual({ block: 'start', behavior: 'auto' })
  })

  test('a Today pressed on a phone is forgotten when the screen widens: no unexpected scroll', async () => {
    const listeners = new Set<() => void>()
    const media = { phone: true }
    vi.stubGlobal('matchMedia', (query: string) => ({
      get matches() {
        return query === '(max-width: 639px)' && media.phone
      },
      media: query,
      onchange: null,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
      addListener() {},
      removeListener() {},
      dispatchEvent: () => false,
    }))
    Element.prototype.scrollIntoView = () => {}
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
    })
    createFakeApi()
    const page = pageScrolls()
    const { user } = renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    await user.click(screen.getByRole('button', { name: 'Next day' }))
    await screen.findByRole('heading', { name: 'Schedule' })
    await user.click(screen.getByRole('button', { name: 'Today' }))
    await screen.findByRole('heading', { name: "Today's schedule" })

    media.phone = false
    act(() => listeners.forEach((listener) => listener()))
    await scheduleLoaded()
    await settle()
    expect(page.calls).toHaveLength(0)
  })
})

// --- Popover Escape ----------------------------------------------------------------------------

test('Escape closes the room details popover from its button too', async () => {
  createFakeApi()
  const { user } = renderApp('/')
  await scheduleLoaded()
  const trigger = screen.getByRole('button', { name: 'Classroom details' })
  await user.click(trigger)
  await screen.findByRole('dialog', { name: 'Classroom' })

  await user.keyboard('{Shift>}{Tab}{/Shift}') // back to the button: the popover stays open
  expect(trigger).toHaveFocus()
  expect(screen.getByRole('dialog', { name: 'Classroom' })).toBeInTheDocument()

  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog', { name: 'Classroom' })).toBeNull()
  expect(trigger).toHaveFocus()
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
})

// --- Phone agenda: a free stretch under way starts at the current time ---------------------------

describe('phone agenda times', () => {
  test('a free stretch that began earlier starts at the current time, and only whole half hours ahead can be booked', async () => {
    mediaMatches({ phone: true })
    const tick = controllableClockTick()
    const api = createFakeApi()
    api.addBooking({ title: 'Early call', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: false })
    api.addBooking({ title: 'Budget review', start_at: at(TODAY, '10:00'), end_at: at(TODAY, '11:00'), mine: false })
    renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    act(() => tick.tick(10 * 60_000)) // 09:10

    const agenda = screen.getByRole('region', { name: "Today's schedule" })
    expect(within(agenda).getByText('09:10 – 10:00')).toBeInTheDocument()
    expect(within(agenda).getByText('Available now')).toBeInTheDocument()
    expect(within(agenda).queryByText('08:30 – 10:00')).not.toBeInTheDocument()
    // The booking that follows keeps its own times.
    expect(within(agenda).getByRole('button', { name: /^Budget review, 10:00 to 11:00/ })).toHaveTextContent('10:00 – 11:00')

    // Display only: the half hour already under way is not offered.
    const times = within(screen.getByRole('list', { name: 'Available times' })).getAllByRole('button')
    expect(times[0]).toHaveAccessibleName('Book Classroom from 09:30')
    expect(screen.queryByRole('button', { name: 'Book Classroom from 09:00' })).not.toBeInTheDocument()
  })

  test('next to a booking in progress, the free time after it keeps its own start', async () => {
    mediaMatches({ phone: true })
    const api = createFakeApi()
    api.addBooking({ title: 'Stand-up', start_at: at(TODAY, '08:30'), end_at: at(TODAY, '09:30') })
    renderApp('/')

    const agenda = await screen.findByRole('region', { name: "Today's schedule" })
    expect(within(agenda).getByRole('button', { name: /^Stand-up, 08:30 to 09:30, your booking, in progress/ })).toHaveTextContent('08:30 – 09:30')
    expect(within(agenda).getByText('09:30 – 18:00')).toBeInTheDocument()
    expect(within(agenda).getByText('Available')).toBeInTheDocument()
    expect(within(agenda).queryByText('Available now')).not.toBeInTheDocument()
  })

  test('after closing time the day’s free time keeps its real hours, as “Not booked”', async () => {
    mediaMatches({ phone: true })
    const tick = controllableClockTick()
    createFakeApi()
    const { user } = renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    act(() => tick.tick(10 * 60 * 60_000)) // 19:00, after the 18:00 close

    await user.click(screen.getByRole('button', { name: 'Show earlier today · 1 item' }))
    const agenda = screen.getByRole('region', { name: "Today's schedule" })
    expect(within(agenda).getByText('08:00 – 18:00')).toBeInTheDocument()
    expect(within(agenda).getByText('Not booked')).toBeInTheDocument()
    expect(within(agenda).queryByText(/^19:00 –/)).not.toBeInTheDocument()
  })

  test('with reduced motion, Today jumps to the free time under way, which starts now', async () => {
    mediaMatches({ phone: true, reducedMotion: true })
    const tick = controllableClockTick()
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = function (this: Element, options?: ScrollIntoViewOptions | boolean) {
      scrolled(this, options)
    }
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
    })
    createFakeApi()
    const { user } = renderApp('/')
    await screen.findByRole('heading', { name: "Today's schedule" })
    act(() => tick.tick(25 * 60_000)) // 09:25

    await user.click(screen.getByRole('button', { name: 'Today' }))
    const [element, options] = last(scrolled.mock.calls)
    expect(element).toHaveAttribute('data-agenda-now')
    expect(element).toHaveTextContent('Now 09:25')
    expect(options).toEqual({ block: 'center', behavior: 'auto' })
    expect(element.nextElementSibling).toHaveTextContent('09:25 – 18:00Available now')
  })
})
