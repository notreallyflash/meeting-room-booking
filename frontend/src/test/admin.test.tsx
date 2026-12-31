import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import type { AuditEntry } from '../api/types'
import { at, createFakeApi, HUDDLE_ROOM, LAYLA, NOURA, OMAR, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** The fake API signed in as an Office Administrator, with bookings by two employees. */
function asAdmin(): FakeApi {
  const api = createFakeApi()
  api.state.employee = NOURA
  api.state.rooms.push({ ...HUDDLE_ROOM })
  api.addBooking({ title: 'Layla planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  api.addBooking({
    title: 'Omar review',
    start_at: at('2026-12-07', '10:00'),
    end_at: at('2026-12-07', '11:00'),
    mine: false,
    room_id: HUDDLE_ROOM.id,
  })
  return api
}

/** The main navigation, once the signed-in app has loaded. */
function nav() {
  return screen.findByRole('navigation', { name: 'Main' })
}

// --- Who sees what -------------------------------------------------------------------------

test('an ordinary employee has no Admin tab and makes no admin requests', async () => {
  const api = createFakeApi()
  renderApp('/')

  const main = await nav()
  await within(main).findByRole('link', { name: 'My Bookings' })

  expect(within(main).queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
  expect(api.calls.filter((call) => call.path.startsWith('/admin'))).toEqual([])
})

test('an employee who opens /admin directly sees a notice and no admin data', async () => {
  const api = createFakeApi()
  renderApp('/admin')

  expect(await screen.findByText('This page is for Office Administrators.')).toBeInTheDocument()
  expect(screen.queryByRole('tab')).not.toBeInTheDocument()
  expect(api.calls.filter((call) => call.path.startsWith('/admin'))).toEqual([])
})

test('the server refuses an employee even if the app asked (403)', async () => {
  const api = createFakeApi()
  const response = await fetch('/api/v1/admin/bookings')
  expect(response.status).toBe(403)
  expect(api.state.adminRequests).toBe(0)
})

test('an Office Administrator gets the Admin tab next to the employee sections', async () => {
  asAdmin()
  const { user } = renderApp('/')

  const main = await nav()
  const admin = await within(main).findByRole('link', { name: 'Admin' })
  expect(within(main).getByRole('link', { name: 'Room Schedule' })).toBeInTheDocument()
  expect(within(main).getByRole('link', { name: 'My Bookings' })).toBeInTheDocument()

  await user.click(admin)

  expect(await screen.findByRole('heading', { name: 'Admin' })).toBeInTheDocument()
  expect(screen.getByRole('tab', { name: 'All bookings' })).toHaveAttribute('aria-selected', 'true')
  expect(document.title).toBe('Admin · Atrium')
})

test('on a phone the bottom bar shows "Schedule" on one line; the link is still named "Room Schedule"', async () => {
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
  asAdmin()
  renderApp('/')

  const main = await nav()
  const links = await within(main).findAllByRole('link')
  // Four sections for an administrator, so each takes a short label on a phone.
  expect(links.map((link) => link.textContent)).toEqual(['Schedule', 'Bookings', 'Actions', 'Admin'])
  // The visible word is short; the accessible name stays "Room Schedule".
  expect(within(main).getByRole('link', { name: 'Room Schedule' })).toHaveAttribute('aria-current', 'page')
  expect(within(main).queryByRole('link', { name: 'Schedule' })).not.toBeInTheDocument()
  for (const link of links) expect(link).toHaveClass('whitespace-nowrap')
  // The page title keeps the full name.
  expect(document.title).toBe('Room Schedule · Atrium')
})

test('the admin sections follow the tabs pattern: one Tab stop, labelled panel, arrow keys', async () => {
  asAdmin()
  const { user } = renderApp('/admin')

  const tabs = await screen.findAllByRole('tab')
  expect(tabs.map((tab) => tab.textContent)).toEqual(['All bookings', 'Rooms', 'Utilisation', 'Audit trail'])
  const [bookings, rooms, , audit] = tabs
  // Only the selected tab is in the Tab order, and it controls the labelled panel.
  expect(tabs.map((tab) => tab.tabIndex)).toEqual([0, -1, -1, -1])
  const panel = screen.getByRole('tabpanel', { name: 'All bookings' })
  expect(bookings).toHaveAttribute('aria-controls', panel.id)

  bookings.focus()
  await user.keyboard('{ArrowRight}')
  expect(rooms).toHaveFocus()
  expect(rooms).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByRole('tabpanel', { name: 'Rooms' })).toBeInTheDocument()
  expect(screen.getByTestId('location')).toHaveTextContent('/admin?view=rooms')
  expect(tabs.map((tab) => tab.tabIndex)).toEqual([-1, 0, -1, -1])

  await user.keyboard('{End}')
  expect(audit).toHaveFocus()
  expect(screen.getByRole('tabpanel', { name: 'Audit trail' })).toBeInTheDocument()
  await user.keyboard('{ArrowRight}') // wraps to the first
  expect(bookings).toHaveFocus()
  await user.keyboard('{ArrowLeft}') // wraps to the last
  expect(audit).toHaveFocus()
  await user.keyboard('{Home}')
  expect(bookings).toHaveFocus()
  expect(screen.getByRole('tabpanel', { name: 'All bookings' })).toBeInTheDocument()

  // Tab leaves the strip for the panel's content instead of visiting the other tabs.
  await user.tab()
  expect(rooms).not.toHaveFocus()
  expect(screen.getByRole('tabpanel')).toContainElement(document.activeElement as HTMLElement)
})

// --- All bookings ------------------------------------------------------------------------

test('all employees’ bookings are listed with booker and room', async () => {
  asAdmin()
  renderApp('/admin')

  const panel = await screen.findByRole('region', { name: 'All bookings' })
  const rows = await within(panel).findAllByRole('listitem')

  expect(rows).toHaveLength(2)
  expect(rows[0]).toHaveTextContent('Layla planning')
  expect(rows[0]).toHaveTextContent(`${LAYLA.full_name} (${LAYLA.email})`)
  expect(rows[0]).toHaveTextContent('Classroom')
  expect(rows[1]).toHaveTextContent('Omar review')
  expect(rows[1]).toHaveTextContent(OMAR.full_name)
  expect(rows[1]).toHaveTextContent('Huddle Room')
  expect(within(panel).getByText('2 found')).toBeInTheDocument()
})

test('filters are sent to the server and an empty result says so', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin')
  const panel = await screen.findByRole('region', { name: 'All bookings' })
  await within(panel).findAllByRole('listitem')

  await user.type(within(panel).getByRole('searchbox', { name: 'Search' }), 'omar')

  await waitFor(() => expect(within(panel).getAllByRole('listitem')).toHaveLength(1))
  expect(api.calls[api.calls.length - 1]?.query).toContain('search=omar')

  await user.selectOptions(within(panel).getByRole('combobox', { name: 'Status' }), 'cancelled')
  expect(await within(panel).findByText('No bookings match these filters.')).toBeInTheDocument()
})

test('cancelling on behalf needs a reason, then records it and tells the admin', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin')
  const panel = await screen.findByRole('region', { name: 'All bookings' })
  await user.click(await within(panel).findByRole('button', { name: 'Cancel Layla planning' }))

  const dialog = await screen.findByRole('dialog', { name: 'Cancel on the employee’s behalf' })
  await user.click(within(dialog).getByRole('button', { name: 'Cancel booking' }))
  expect(within(dialog).getByText('Give a reason; the employee will see it.')).toBeInTheDocument()
  expect(api.callsTo('POST', `/admin/bookings/${api.state.bookings[0].id}/cancel`)).toHaveLength(0)

  await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Fire drill')
  await user.click(within(dialog).getByRole('button', { name: 'Cancel booking' }))

  expect(await screen.findByText('Cancelled “Layla planning” for Layla Test.')).toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(api.state.bookings[0].status).toBe('cancelled')
  expect(api.callsTo('POST', `/admin/bookings/${api.state.bookings[0].id}/cancel`)[0].body).toEqual({
    reason: 'Fire drill',
  })
  expect(await within(panel).findByText('Cancelled by Noura Admin: “Fire drill”')).toBeInTheDocument()
})

test('a refused cancellation keeps the dialog open with the server’s message', async () => {
  const api = asAdmin()
  const id = api.state.bookings[0].id
  api.fail('POST', `/admin/bookings/${id}/cancel`, { status: 409, detail: 'This booking is already cancelled.' })
  const { user } = renderApp('/admin')
  await user.click(await screen.findByRole('button', { name: 'Cancel Layla planning' }))
  const dialog = await screen.findByRole('dialog')
  await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Clash')
  await user.click(within(dialog).getByRole('button', { name: 'Cancel booking' }))

  expect(await within(dialog).findByText('This booking is already cancelled.')).toBeInTheDocument()
})

test('a failed load offers to try again', async () => {
  const api = asAdmin()
  api.fail('GET', '/admin/bookings', { status: 500 })
  const { user } = renderApp('/admin')

  await user.click(await screen.findByRole('button', { name: 'Try again' }))

  expect(await screen.findByText('Layla planning', { selector: 'p' })).toBeInTheDocument()
})

// --- Rooms -----------------------------------------------------------------------------

test('an admin creates a room and employees can then pick it', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin?view=rooms')

  await user.click(await screen.findByRole('button', { name: 'New room' }))
  const dialog = await screen.findByRole('dialog', { name: 'New room' })
  await user.click(within(dialog).getByRole('button', { name: 'Create room' }))
  expect(within(dialog).getByText('Give the room a name.')).toBeInTheDocument()

  await user.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'Quiet Corner')
  await user.type(within(dialog).getByRole('textbox', { name: /Capacity/ }), '2')
  await user.click(within(dialog).getByRole('checkbox', { name: 'Whiteboard' }))
  await user.click(within(dialog).getByRole('button', { name: 'Create room' }))

  expect(await screen.findByText('Room “Quiet Corner” created.')).toBeInTheDocument()
  expect(api.callsTo('POST', '/admin/rooms')[0].body).toEqual({
    name: 'Quiet Corner',
    capacity: 2,
    description: null,
    amenities: ['whiteboard'],
  })
  expect(await screen.findByText('Quiet Corner', { selector: 'p' })).toBeInTheDocument()
  expect(api.state.audit[0].action).toBe('room.create')
})

test('a duplicate room name shows the server’s answer', async () => {
  asAdmin()
  const { user } = renderApp('/admin?view=rooms')
  await user.click(await screen.findByRole('button', { name: 'New room' }))
  const dialog = await screen.findByRole('dialog', { name: 'New room' })
  await user.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'classroom')
  await user.type(within(dialog).getByRole('textbox', { name: /Capacity/ }), '8')
  await user.click(within(dialog).getByRole('button', { name: 'Create room' }))

  expect(await within(dialog).findByText('A room with that name already exists.')).toBeInTheDocument()
})

test('editing a room sends only the form and shows the new capacity', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin?view=rooms')
  await user.click(await screen.findByRole('button', { name: 'Edit Huddle Room' }))
  const dialog = await screen.findByRole('dialog', { name: 'Edit Huddle Room' })
  const capacity = within(dialog).getByRole('textbox', { name: /Capacity/ })
  expect(capacity).toHaveValue('4')

  await user.clear(capacity)
  await user.type(capacity, '6')
  await user.click(within(dialog).getByRole('button', { name: 'Save changes' }))

  expect(await screen.findByText('Room “Huddle Room” saved.')).toBeInTheDocument()
  expect(api.callsTo('PATCH', `/admin/rooms/${HUDDLE_ROOM.id}`)[0].body).toMatchObject({ capacity: 6 })
  expect(await screen.findByText(/Up to 6 people/)).toBeInTheDocument()
})

test('deactivating asks first, warns about kept bookings, and can be undone', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin?view=rooms')
  await user.click(await screen.findByRole('button', { name: 'Deactivate Huddle Room' }))

  const dialog = await screen.findByRole('dialog', { name: 'Deactivate Huddle Room?' })
  expect(within(dialog).getByText(/1 upcoming booking stays in this room/)).toBeInTheDocument()
  expect(api.state.rooms.find((r) => r.id === HUDDLE_ROOM.id)?.is_active).toBe(true)

  await user.type(within(dialog).getByRole('textbox', { name: /Reason/ }), 'Renovation')
  await user.click(within(dialog).getByRole('button', { name: 'Deactivate room' }))

  expect(await screen.findByText('Room “Huddle Room” deactivated.')).toBeInTheDocument()
  expect(api.state.rooms.find((r) => r.id === HUDDLE_ROOM.id)?.is_active).toBe(false)
  expect(api.state.bookings[1].status).toBe('confirmed')
  expect(api.state.audit[0]).toMatchObject({ action: 'room.deactivate', reason: 'Renovation' })

  await user.click(await screen.findByRole('button', { name: 'Activate Huddle Room' }))
  await user.click(await screen.findByRole('button', { name: 'Activate room' }))
  expect(await screen.findByText('Room “Huddle Room” activated.')).toBeInTheDocument()
})

// --- Utilisation and audit ------------------------------------------------------------------

test('utilisation shows each room’s share of open time', async () => {
  const api = asAdmin()
  api.state.utilisation = [
    {
      room_id: HUDDLE_ROOM.id,
      room_name: 'Huddle Room',
      is_active: true,
      capacity: 4,
      bookings: 3,
      booked_minutes: 180,
      open_minutes: 600,
      utilisation: 0.3,
      average_attendees: 3,
    },
    {
      room_id: 'x',
      room_name: 'Store',
      is_active: false,
      capacity: 2,
      bookings: 0,
      booked_minutes: 0,
      open_minutes: 0,
      utilisation: null,
      average_attendees: null,
    },
  ]
  renderApp('/admin?view=utilisation')

  const huddle = await screen.findByRole('row', { name: /Huddle Room/ })
  expect(huddle).toHaveTextContent('3 h of 10 h')
  expect(huddle).toHaveTextContent('30%')
  expect(huddle).toHaveTextContent('3.0')
  expect(screen.getByRole('row', { name: /Store/ })).toHaveTextContent('No open time')
  expect(api.calls.find((call) => call.path === '/admin/utilisation')?.query).toBe(
    '?from=2026-11-30&to=2026-12-06',
  )
})

test('the audit trail lists changes, and an empty one says so', async () => {
  const api = asAdmin()
  const { user } = renderApp('/admin?view=audit')
  expect(await screen.findByText('Nothing has been changed by an administrator yet.')).toBeInTheDocument()

  api.state.audit.push({
    id: 'a1',
    created_at: '2026-12-06T08:30:00+03:00',
    actor_name: null,
    action: 'role.grant',
    target_type: 'employee',
    target_id: NOURA.id,
    reason: 'Pilot office manager',
    detail: {},
  })
  await user.click(screen.getByRole('tab', { name: 'Rooms' }))
  await user.click(screen.getByRole('tab', { name: 'Audit trail' }))

  expect(await screen.findByText('Owner (operator tool)')).toBeInTheDocument()
  expect(screen.getByText('Reason: Pilot office manager')).toBeInTheDocument()
})

test('each audit entry names what it acted on and shows before and after', async () => {
  const api = asAdmin()
  const entry = (id: string, fields: Partial<AuditEntry>): AuditEntry => ({
    id,
    created_at: '2026-12-06T08:30:00+03:00',
    actor_name: 'Noura Admin',
    action: 'room.update',
    target_type: 'room',
    target_id: HUDDLE_ROOM.id,
    reason: null,
    detail: {},
    ...fields,
  })
  api.state.audit.push(
    entry('a1', {
      detail: {
        capacity: { from: 4, to: 6 },
        amenities: { from: ['display'], to: ['display', 'whiteboard'] },
        description: { from: 'Old text', to: 'New text' },
      },
    }),
    entry('a2', { action: 'room.deactivate', reason: 'Renovation', detail: { upcoming_bookings: 1 } }),
    entry('a3', {
      action: 'booking.cancel',
      target_type: 'booking',
      target_id: '00000000-0000-4000-8000-000000000999',
      reason: 'Fire drill',
      detail: {
        employee_id: LAYLA.id,
        room_id: HUDDLE_ROOM.id,
        start_at: '2026-12-07T07:00:00+00:00',
        end_at: '2026-12-07T08:00:00+00:00',
      },
    }),
    entry('a4', {
      actor_name: null,
      action: 'role.grant',
      target_type: 'employee',
      target_id: OMAR.id,
      detail: { role: { from: 'employee', to: 'admin' }, by: 'scripts/admin_role.py' },
    }),
  )
  renderApp('/admin?view=audit')

  const items = await screen.findAllByRole('listitem')
  const edited = items.find((item) => item.textContent?.includes('edited a room'))!
  expect(edited).toHaveTextContent('edited a room: Huddle Room')
  expect(within(edited).getByRole('list', { name: 'Changes' })).toHaveTextContent(
    'Capacity: 4 → 6Amenities: Display → Display, WhiteboardDescription changed',
  )
  const deactivated = items.find((item) => item.textContent?.includes('deactivated a room'))!
  expect(deactivated).toHaveTextContent('deactivated a room: Huddle Room')
  expect(deactivated).toHaveTextContent('1 upcoming booking kept')
  const cancelled = items.find((item) => item.textContent?.includes('cancelled a booking'))!
  expect(cancelled).toHaveTextContent('cancelled a booking: Huddle Room, Mon 7 Dec 2026, 10:00 – 11:00')
  const granted = items.find((item) => item.textContent?.includes('made an office administrator'))!
  expect(granted).toHaveTextContent('Role: Employee → Office Administrator')
  expect(granted).not.toHaveTextContent('admin_role')
  // Never an id.
  for (const item of items) expect(item.textContent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}-/)
})

// --- What the booker sees ------------------------------------------------------------------

test('the booker sees that the office cancelled their booking, and why', async () => {
  const api = createFakeApi()
  const booking = api.addBooking({
    title: 'Team sync',
    start_at: at('2026-12-08', '10:00'),
    end_at: at('2026-12-08', '11:00'),
    status: 'cancelled',
  })
  booking.cancel_reason = 'Fire drill'
  const { user } = renderApp('/bookings?scope=past')

  const row = await screen.findByRole('button', { name: /Team sync/ })
  expect(row).toHaveTextContent('Cancelled by the office')

  await user.click(row)
  const dialog = await screen.findByRole('dialog', { name: 'Team sync' })
  expect(await within(dialog).findByText('Reason: Fire drill')).toBeInTheDocument()
  expect(within(dialog).getByText('The office')).toBeInTheDocument()
})

// --- Sign-out ----------------------------------------------------------------------------

test('signing out forgets every admin list, so the next person never sees them', async () => {
  asAdmin()
  const { user, queryClient } = renderApp('/admin')
  await screen.findByText('Layla planning', { selector: 'p' })
  expect(queryClient.getQueryCache().findAll({ queryKey: ['admin'] }).length).toBeGreaterThan(0)

  await user.click(screen.getByRole('button', { name: 'Log out' }))

  await screen.findByRole('button', { name: /sign in/i })
  expect(queryClient.getQueryCache().findAll({ queryKey: ['admin'] })).toEqual([])
  expect(screen.queryByText('Layla planning')).not.toBeInTheDocument()
})

// --- Batch 2: quieter booking list, utilisation on phones ----------------------------------

test('the booking list marks only exceptions, and Cancel is a neutral action that opens the red confirm', async () => {
  const api = asAdmin()
  api.addBooking({ title: 'Morning standup', start_at: at(TODAY, '08:00'), end_at: at(TODAY, '08:30'), mine: false })
  api.addBooking({ title: 'Dropped review', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), status: 'cancelled' })
  const { user } = renderApp('/admin')
  const panel = await screen.findByRole('region', { name: 'All bookings' })
  await within(panel).findAllByRole('listitem')
  const row = (title: string) => within(panel).getByText(title, { selector: 'p' }).closest('li')!

  // Confirmed is the normal state: no badge. Ended and Cancelled keep theirs.
  expect(within(panel).getByRole('list')).not.toHaveTextContent('Confirmed')
  expect(within(row('Morning standup')).getByText('Ended')).toBeInTheDocument()
  expect(within(row('Dropped review')).getByText('Cancelled')).toBeInTheDocument()
  expect(row('Layla planning')).not.toHaveTextContent(/Ended|Cancelled/)

  // Cancel: outlined and neutral, named for its booking; none on ended or cancelled rows.
  const cancel = within(row('Layla planning')).getByRole('button', { name: 'Cancel Layla planning' })
  expect(cancel).toHaveClass('border-line-strong', 'text-ink')
  expect(cancel.className).not.toMatch(/danger/)
  expect(within(row('Morning standup')).queryByRole('button')).not.toBeInTheDocument()
  expect(within(row('Dropped review')).queryByRole('button')).not.toBeInTheDocument()

  // The confirmation stays explicitly destructive.
  await user.click(cancel)
  const dialog = await screen.findByRole('dialog', { name: 'Cancel on the employee’s behalf' })
  expect(within(dialog).getByRole('button', { name: 'Cancel booking' })).toHaveClass('bg-danger')
})

test('on a phone, utilisation is one card per room with the figures written out', async () => {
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
  const api = asAdmin()
  api.state.utilisation = [
    {
      room_id: HUDDLE_ROOM.id,
      room_name: 'Huddle Room',
      is_active: true,
      capacity: 4,
      bookings: 3,
      booked_minutes: 180,
      open_minutes: 600,
      utilisation: 0.3,
      average_attendees: 3,
    },
    {
      room_id: 'x',
      room_name: 'Store',
      is_active: false,
      capacity: 2,
      bookings: 0,
      booked_minutes: 0,
      open_minutes: 0,
      utilisation: null,
      average_attendees: null,
    },
  ]
  renderApp('/admin?view=utilisation')

  const cards = await screen.findByRole('list', { name: 'Utilisation by room' })
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
  const huddle = within(cards).getByRole('listitem', { name: 'Huddle Room' })
  // The share in words, not only as the bar's length or colour.
  expect(huddle).toHaveTextContent('30% of open time booked')
  const figures = (card: HTMLElement) =>
    Object.fromEntries(within(card).getAllByRole('term').map((term) => [term.textContent, term.nextElementSibling?.textContent]))
  expect(figures(huddle)).toEqual({ Booked: '3 h of 10 h', Bookings: '3', 'Avg. attendees': '3.0' })
  const bar = huddle.querySelector('[aria-hidden="true"] > span') as HTMLElement
  expect(bar.style.width).toBe('30%')

  const store = within(cards).getByRole('listitem', { name: 'Store' })
  expect(store).toHaveTextContent('(inactive)')
  expect(store).toHaveTextContent('No open time')
  expect(figures(store)).toEqual({ Booked: '0 h of 0 h', Bookings: '0', 'Avg. attendees': '—' })
})

// --- Regressions found in browser QA -------------------------------------------------------

test('the selected tab is brought back into view when the strip narrows (a scrollbar appearing at 320px)', async () => {
  // Found at 320px: "Audit trail" was scrolled into view, then the page scrollbar appeared,
  // the strip lost 15px and the tab was left cut off. jsdom has no layout: sizes are stubbed.
  const observed: { callback: ResizeObserverCallback; targets: Element[] }[] = []
  vi.stubGlobal(
    'ResizeObserver',
    class {
      targets: Element[] = []
      constructor(callback: ResizeObserverCallback) {
        observed.push({ callback, targets: this.targets })
      }
      observe(target: Element) {
        this.targets.push(target)
      }
      unobserve() {}
      disconnect() {}
    },
  )
  asAdmin()
  renderApp('/admin?view=audit')
  const strip = await screen.findByRole('tablist', { name: 'Admin sections' })
  const audit = screen.getByRole('tab', { name: 'Audit trail' })
  let scrollLeft = 0
  Object.defineProperty(strip, 'scrollLeft', { get: () => scrollLeft, set: (value: number) => (scrollLeft = value) })
  const box = { left: 16, right: 304 } // the strip
  vi.spyOn(strip, 'getBoundingClientRect').mockImplementation(() => ({ ...box }) as DOMRect)
  // The tab sits at 220-304 inside the strip's content, moved left by the strip's scroll.
  vi.spyOn(audit, 'getBoundingClientRect').mockImplementation(() => ({ left: 220 - scrollLeft, right: 304 - scrollLeft }) as DOMRect)

  const resize = () => act(() => observed.forEach(({ callback, targets }) => targets.includes(strip) && callback([], {} as ResizeObserver)))
  resize() // the tab fits: nothing moves
  expect(scrollLeft).toBe(0)
  box.right = 289 // the page scrollbar appears: 15px narrower
  resize()
  expect(scrollLeft).toBe(15)
  expect(audit.getBoundingClientRect().right).toBeLessThanOrEqual(box.right)
  // The tabs themselves are watched too, for a tab that widens when the web font arrives.
  expect(observed.some(({ targets }) => targets.includes(audit))).toBe(true)
})

test('utilisation asks nothing while a date is missing, and asks again once both are set', async () => {
  const api = asAdmin()
  renderApp('/admin?view=utilisation')
  const from = await screen.findByLabelText('From')
  const to = screen.getByLabelText('To')
  const requests = () => api.calls.filter((call) => call.path === '/admin/utilisation').map((call) => call.query)
  await waitFor(() => expect(requests()).toEqual(['?from=2026-11-30&to=2026-12-06']))

  fireEvent.change(from, { target: { value: '' } })
  expect(await screen.findByText('Choose both dates.')).toBeInTheDocument()
  fireEvent.change(from, { target: { value: '2026-11-02' } })
  await waitFor(() => expect(requests()).toEqual(['?from=2026-11-30&to=2026-12-06', '?from=2026-11-02&to=2026-12-06']))

  fireEvent.change(to, { target: { value: '' } })
  expect(await screen.findByText('Choose both dates.')).toBeInTheDocument()
  fireEvent.change(to, { target: { value: '2026-11-08' } })
  await waitFor(() => expect(requests()).toHaveLength(3))
  expect(requests()[2]).toBe('?from=2026-11-02&to=2026-11-08')

  // Never a request missing either date: those are what the server refused with 422.
  fireEvent.change(from, { target: { value: '' } })
  fireEvent.change(to, { target: { value: '' } })
  expect(await screen.findByText('Choose both dates.')).toBeInTheDocument()
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(requests()).toHaveLength(3)
  expect(requests().every((query) => /from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}$/.test(query))).toBe(true)
})
