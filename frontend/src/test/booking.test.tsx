import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Dialog } from '../components/ui/Dialog'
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
  const dialog = await screen.findByRole('dialog', { name: 'Book Classroom' })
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
  expect(within(screen.getByRole('group', { name: 'Classroom' })).getByRole('button', { name: /^Design review/ })).toBe(block)
  expect(screen.queryByRole('button', { name: 'Book Classroom from 11:00, Sunday 6 December 2026' })).not.toBeInTheDocument()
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

  await user.click(await screen.findByRole('button', { name: 'Book Classroom from 15:30, Sunday 6 December 2026' }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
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
  await user.click(times.getByRole('button', { name: 'Book Classroom from 14:00' }))

  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('14:00'))
})

test('the booking form’s actions share one row, pinned to the dialog’s bottom on phones', async () => {
  // jsdom applies no CSS: the row's classes are checked here, the real layout in the browser.
  createFakeApi()
  const { user } = renderApp('/')
  await user.click(await screen.findByRole('button', { name: 'Book a room' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))

  const book = dialog.getByRole('button', { name: 'Book room' })
  const close = dialog.getByRole('button', { name: 'Close' })
  const actions = book.parentElement!
  expect(actions).toHaveAttribute('data-dialog-actions')
  expect(actions).toContainElement(close)
  expect(actions).toHaveClass('flex', 'max-sm:sticky', 'max-sm:bottom-0', 'max-sm:bg-surface', 'sm:justify-end')
  expect(actions).not.toHaveClass('flex-col-reverse')
  // Close first, the primary action last, as on wider screens; both still 44px tall on phones.
  expect(close.compareDocumentPosition(book) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(book).toHaveClass('h-11')
  expect(close).toHaveClass('h-11')
})

test('while saving, the pinned action row keeps both actions off and Escape cannot dismiss the dialog', async () => {
  // The phone action row (UX Batch 1) must keep the saving guard (closeDisabled, one booking).
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  const release = api.hold('POST', '/bookings')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  const saving = await dialog.findByRole('button', { name: 'Booking…' })
  const actions = saving.parentElement!
  expect(actions).toHaveAttribute('data-dialog-actions')
  expect(saving).toBeDisabled()
  expect(within(actions).getByRole('button', { name: 'Close' })).toBeDisabled()
  expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeDisabled()
  await user.keyboard('{Escape}')
  expect(screen.getByRole('dialog', { name: 'Book Classroom' })).toBeInTheDocument()

  release()
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
})

test('a focused field hidden behind the pinned action row is scrolled clear of it; others are left alone', async () => {
  // jsdom has no layout: the positions are stubbed. On wider screens the row is in the flow,
  // below every field, so nothing is ever hidden and nothing scrolls.
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  const element = screen.getByRole('dialog', { name: 'Book Classroom' }) as HTMLDialogElement
  const scrollBy = vi.fn()
  element.scrollBy = scrollBy
  const frame = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    callback(0)
    return 0
  })
  const at = (node: HTMLElement, top: number, bottom: number) =>
    vi.spyOn(node, 'getBoundingClientRect').mockReturnValue({ top, bottom } as DOMRect)
  const book = dialog.getByRole('button', { name: 'Book room' })
  at(book.parentElement!, 600, 680)

  const description = dialog.getByLabelText(/^Description/)
  at(description, 520, 640) // its bottom 40px under the row's top
  act(() => description.focus())
  expect(scrollBy).toHaveBeenCalledExactlyOnceWith({ top: 52 }) // 40 + the 12px gap

  const title = dialog.getByLabelText('Title')
  at(title, 100, 140) // well clear of the row
  act(() => title.focus())
  act(() => book.focus()) // the row's own buttons are never moved
  expect(scrollBy).toHaveBeenCalledTimes(1)
  frame.mockRestore()
})

test('a focused field’s hint is scrolled clear of the pinned action row too, never the field’s top out of view', async () => {
  // Found at 320px: the Description field was clear, its hint ("Only you can see the
  // description.") stayed half behind the row. The hint is found through aria-describedby,
  // as for any field. jsdom has no layout: the positions are stubbed.
  createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  const element = screen.getByRole('dialog', { name: 'Book Classroom' }) as HTMLDialogElement
  const scrollBy = vi.fn()
  element.scrollBy = scrollBy
  const frame = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    callback(0)
    return 0
  })
  const at = (node: Element, top: number, bottom: number) =>
    vi.spyOn(node, 'getBoundingClientRect').mockReturnValue({ top, bottom } as DOMRect)
  at(element, 0, 680)
  at(dialog.getByRole('button', { name: 'Book room' }).parentElement!, 600, 680)

  const description = dialog.getByLabelText(/^Description/)
  const hint = dialog.getByText('Only you can see the description.')
  expect(description.getAttribute('aria-describedby')?.split(' ')).toContain(hint.id)
  at(description, 500, 590) // the field itself clear of the row (top 600)...
  at(hint, 594, 610) // ...its hint 10px behind it
  act(() => description.focus())
  expect(scrollBy).toHaveBeenLastCalledWith({ top: 22 }) // 10 + the 12px gap

  // A tall field and hint near the dialog's top: scroll at most until the field's top
  // reaches the dialog's top, so what is being typed into never leaves the view.
  const title = dialog.getByLabelText('Title')
  const titleHint = dialog.getByText('Everyone can see the title on the schedule.')
  at(title, 30, 580)
  at(titleHint, 584, 700)
  act(() => title.focus())
  expect(scrollBy).toHaveBeenLastCalledWith({ top: 30 })
  expect(scrollBy).toHaveBeenCalledTimes(2)
  frame.mockRestore()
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
  const dialog = within(await screen.findByRole('dialog', { name: 'Book Classroom' }))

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

// --- After a conflict, the time is never chosen for the employee (audit finding M2) ----

/** Open the dialog, choose 11:00-12:00 and have someone else take 11:00 before Book is pressed. */
async function conflictAtEleven(api: FakeApi, user: UserEvent) {
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '12:00 (1 h)')
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), mine: false })
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await dialog.findByRole('alert')
  // The schedule has been refreshed: 11:00 is no longer offered.
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('11:00'))
  return dialog
}

test('after a conflict no other time is put in place of the one chosen', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await conflictAtEleven(api, user)

  expect(dialog.getByRole('alert')).toHaveTextContent(
    'That time has just been booked by someone else. The available times in Classroom have been updated, so please choose another.',
  )
  // Neither the first free time (09:00) nor any other is selected in its place.
  expect(dialog.getByLabelText('Start')).toHaveValue('')
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('Choose a time')
  expect(dialog.getByLabelText('End')).toHaveValue('')
  expect(dialog.getByLabelText('End')).toBeDisabled()
  expect(dialog.getByText('Choose a start and end time.')).toBeInTheDocument()
  expect(dialog.getByLabelText('Title')).toHaveValue('Design review') // nothing typed is lost
})

test('after a conflict Book stays off, and nothing can be sent, until a new time is chosen', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await conflictAtEleven(api, user)
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)

  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await user.type(dialog.getByLabelText('Title'), '{Enter}') // submitting from the keyboard
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)

  // Choosing a start is enough: its default end is shown, and Book is on again.
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('15:00 (1 h)')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
  expect(dialog.queryByText('Choose a start and end time.')).not.toBeInTheDocument()
})

test('after a conflict the server receives exactly the time chosen next', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await conflictAtEleven(api, user)

  await user.selectOptions(dialog.getByLabelText('Start'), '14:30')
  await user.selectOptions(dialog.getByLabelText('End'), '16:00 (1 h 30 min)')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 14:30 – 16:00.')

  const requests = api.callsTo('POST', '/bookings')
  expect(requests).toHaveLength(2)
  expect(requests[1].body).toMatchObject({
    start_at: '2026-12-06T11:30:00.000Z', // 14:30 in Kuwait
    end_at: '2026-12-06T13:00:00.000Z', // 16:00 in Kuwait
  })
})

test('a refused room clears the time too, so the next booking is a fresh, explicit choice', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  api.fail('POST', '/bookings', { status: 409, detail: 'This room is not available for booking.' })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('Classroom is no longer available for booking.')
  expect(dialog.getByLabelText('Start')).toHaveValue('')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
})

test('without a conflict the dialog still opens on the first free time, ready to book', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)

  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('09:00')
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('10:00 (1 h)')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
  expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('Choose a time')
})

/** Open the dialog on 11:00 and have the rest of the day taken before Book is pressed. */
async function conflictLeavingNothing(api: FakeApi, user: UserEvent) {
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  const allDay = api.addBooking({ title: 'Offsite', start_at: at(TODAY, '09:00'), end_at: at(TODAY, '18:00'), mine: false })
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await dialog.findByRole('alert')
  return { dialog, allDay }
}

test('a conflict that leaves no free time says so, rather than asking for another time', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { dialog } = await conflictLeavingNothing(api, user)

  await waitFor(() =>
    expect(dialog.getByRole('alert')).toHaveTextContent(
      'That time has just been booked by someone else, and no other time is free in Classroom on this date. Choose another date.',
    ),
  )
  expect(dialog.getByRole('alert')).not.toHaveTextContent('please choose another')
  expect(dialog.getByText('No time is available on this date.')).toBeInTheDocument()
  expect(dialog.queryByLabelText('Start')).not.toBeInTheDocument()
})

test('with no free time left, Book stays off and neither a click nor Enter sends anything', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { dialog } = await conflictLeavingNothing(api, user)
  await dialog.findByText('No time is available on this date.')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)

  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
})

test('when time frees up again, Book comes back only once the employee picks a time, and sends that time', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const { dialog, allDay } = await conflictLeavingNothing(api, user)
  await dialog.findByText('No time is available on this date.')

  // The all-day booking is cancelled, and the times are refreshed.
  allDay.status = 'cancelled'
  await queryClient.invalidateQueries({ queryKey: ['availability'] })

  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).toContain('13:00'))
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('Choose a time') // nothing picked for them
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)

  await user.selectOptions(dialog.getByLabelText('Start'), '13:00')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 13:00 – 14:00.')
  const requests = api.callsTo('POST', '/bookings')
  expect(requests).toHaveLength(2)
  expect(requests[1].body).toMatchObject({
    start_at: '2026-12-06T10:00:00.000Z', // 13:00 in Kuwait
    end_at: '2026-12-06T11:00:00.000Z',
  })
})

test('while the times are refreshed after a conflict nothing can be sent, and a time picked meanwhile is not kept', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:00'), end_at: at(TODAY, '12:00'), mine: false })
  const release = api.hold('GET', '/availability')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  // The 409 has arrived; the refreshed times have not. The old list is still on screen.
  await waitFor(() => expect(api.callsTo('GET', '/availability').length).toBeGreaterThan(1))
  expect(dialog.getByRole('button', { name: 'Booking…' })).toBeDisabled()
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00') // picked from the old list
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)

  release()
  expect(await dialog.findByRole('alert')).toHaveTextContent('That time has just been booked by someone else.')
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('11:00'))
  // Only a time chosen from the refreshed list counts.
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('Choose a time')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
})

test('a later refresh of the times keeps Book off until it is done', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()

  // A refresh (as when the employee comes back to the tab) is under way.
  const release = api.hold('GET', '/availability')
  void queryClient.invalidateQueries({ queryKey: ['availability'] })
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled())
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  release()
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled())
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('14:00') // still free: kept
})

test('while another day’s times load, Book is off and Enter sends nothing; then the first free time is offered as before', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('GET', '/availability')

  await user.clear(dialog.getByLabelText('Date'))
  await user.type(dialog.getByLabelText('Date'), '2026-12-07')
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeDisabled()) // loading
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  release()
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('08:00'))
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('09:00 (1 h)')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
})

/** The dialog's form, to submit it directly (as Enter would), whatever the Book button's state. */
function bookingForm(): HTMLFormElement {
  return screen.getByRole('dialog', { name: /^Book / }).querySelector('form')!
}

test('a conflict on the time the dialog opened with, never touched, clears it and selects nothing else', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('09:00') // the first free time, untouched
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '09:00'), end_at: at(TODAY, '10:00'), mine: false })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('That time has just been booked by someone else.')
  await waitFor(() => expect(optionTexts(dialog.getByLabelText('Start'))).not.toContain('09:00'))
  // Not the next free time (10:00): nothing.
  expect(dialog.getByLabelText('Start')).toHaveValue('')
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('Choose a time')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  fireEvent.submit(bookingForm())
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
})

test('the form itself refuses to send while the times are loading or being refreshed', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')

  // First load of another day: nothing to send yet.
  let release = api.hold('GET', '/availability')
  await user.clear(dialog.getByLabelText('Date'))
  await user.type(dialog.getByLabelText('Date'), '2026-12-07')
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeDisabled())
  fireEvent.submit(bookingForm())
  release()
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('08:00'))
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  // A refresh while a time is selected: the time on screen is from the old list, so not sent.
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  release = api.hold('GET', '/availability')
  void queryClient.invalidateQueries({ queryKey: ['availability'] })
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled())
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('14:00') // still shown
  fireEvent.submit(bookingForm())
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  release()
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled())
  fireEvent.submit(bookingForm())
  await screen.findByRole('status')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
  expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({ start_at: '2026-12-07T11:00:00.000Z' }) // 14:00 Kuwait
})

test('a failed refresh of the times keeps Book off and the form from sending, until the times load again', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()

  // A background refresh fails; the old times are still in the cache.
  api.fail('GET', '/availability', { status: 500 })
  await queryClient.invalidateQueries({ queryKey: ['availability'] })

  expect(await dialog.findByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  fireEvent.submit(bookingForm())
  await user.type(dialog.getByLabelText('Title'), '{Enter}')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  await user.click(dialog.getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled())
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('14:00') // the employee's choice, kept
})

// --- One booking per dialog: nothing changes while a booking is being saved ---------------

test('while a booking is being saved the date and time cannot be changed; then it is confirmed once', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  const release = api.hold('POST', '/bookings')

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('button', { name: 'Booking…' })).toBeDisabled()
  expect(dialog.getByLabelText('Date')).toBeDisabled()
  expect(dialog.getByLabelText('Start')).toBeDisabled()
  expect(dialog.getByLabelText('End')).toBeDisabled()

  release()
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00.')
  expect(screen.queryByRole('dialog', { name: 'Book Classroom' })).not.toBeInTheDocument()
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
  expect(api.state.bookings).toHaveLength(1)
})

test('two submits in the same instant, before the page can show it is saving, send one booking', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')

  // Both events are handled before React renders again (no "Booking…" in between).
  const form = bookingForm()
  act(() => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  })
  await waitFor(() => expect(api.callsTo('POST', '/bookings').length).toBeGreaterThan(0))
  release()

  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
  expect(api.state.bookings).toHaveLength(1)
})

test('a failed save gives the form back as it was, and trying again books once', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.type(dialog.getByLabelText(/Description/), 'Bring the roadmap')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  const release = api.hold('POST', '/bookings')
  api.fail('POST', '/bookings', { status: 500 })

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('button', { name: 'Booking…' })).toBeDisabled()
  release()

  expect(await dialog.findByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  // Usable again, with everything as the employee left it (a server error is not a conflict).
  expect(dialog.getByLabelText('Date')).toBeEnabled()
  expect(dialog.getByLabelText('Start')).toBeEnabled()
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00')
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('12:00 (1 h)')
  expect(dialog.getByLabelText('Title')).toHaveValue('Design review')
  expect(dialog.getByLabelText(/Description/)).toHaveValue('Bring the roadmap')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 11:00 – 12:00.')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(2)
  expect(api.state.bookings).toHaveLength(1)
})

// --- The dialog stays open while a booking is being saved ------------------------------------

/** The <dialog> element itself: a click on it, outside the content, is a click on the backdrop. */
function dialogElement(): HTMLElement {
  return screen.getByRole('dialog', { name: /^Book / })
}

/** Ways of closing the dialog. Escape reaches a modal <dialog> as its 'cancel' event. */
const DISMISSALS: [string, (user: UserEvent) => Promise<unknown>][] = [
  ['the corner close button', (user) => user.click(screen.getByRole('button', { name: 'Close dialog' }))],
  ['Escape', async () => fireEvent(dialogElement(), new Event('cancel', { cancelable: true }))],
  ['a click outside the form', (user) => user.click(dialogElement())],
]

test.each(DISMISSALS)('while a booking is being saved, %s leaves the dialog open; the booking is then confirmed', async (_, dismiss) => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('button', { name: 'Booking…' })).toBeDisabled()
  expect(dialog.getByRole('button', { name: 'Close' })).toBeDisabled()

  await dismiss(user)
  expect(screen.getByRole('dialog', { name: 'Book Classroom' })).toBeInTheDocument()

  release()
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 09:00 – 10:00.')
  expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument()
  expect(api.state.bookings).toHaveLength(1)
})

test('after a failed save the dialog can be closed again, by any means', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  api.fail('POST', '/bookings', { status: 500 })
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await dialog.findByRole('alert')

  expect(dialog.getByRole('button', { name: 'Close' })).toBeEnabled()
  fireEvent(dialogElement(), new Event('cancel', { cancelable: true }))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument())
  expect(api.state.bookings).toHaveLength(0)
})

test('the moment Book is shown again after a failed save, it sends', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')
  api.fail('POST', '/bookings', { status: 500 })
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  release()

  // No moment where Book looks ready but the form would still refuse: submit as soon as it shows.
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled())
  fireEvent.submit(bookingForm())
  await waitFor(() => expect(api.callsTo('POST', '/bookings')).toHaveLength(2))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
})

// --- A dialog the browser closes by itself (repeated Escape) ---------------------------------
//
// jsdom has no modal dialogs (setup.ts stands in for showModal and close, and fires no events),
// so these tests play the browser's part, in the HTML standard's order: a 'cancel' event the
// page cannot prevent, the element closed at once, then 'close' as a separate, later task.
// They check the app's side of it; they are no substitute for a real Chromium run.

/** A close request the page may prevent, as for a first Escape. Returns the event. */
function escapePreventable(element: HTMLDialogElement): Event {
  const cancel = new Event('cancel', { cancelable: true })
  act(() => {
    element.dispatchEvent(cancel)
  })
  return cancel
}

/**
 * A close request the page may not prevent (a repeated Escape): 'cancel' cannot be cancelled and
 * the browser closes the element. Returns the event, and the later 'close' task to fire when wanted.
 */
function escapeForced(element: HTMLDialogElement) {
  const cancel = new Event('cancel', { cancelable: false })
  act(() => {
    element.dispatchEvent(cancel)
  })
  if (!cancel.defaultPrevented && element.open) element.close()
  const fireClose = () =>
    act(() => {
      element.dispatchEvent(new Event('close'))
    })
  return { cancel, fireClose }
}

/** Book with the request held, failing with a 500 if asked; returns the dialog element and the release. */
async function savingBooking(api: FakeApi, user: UserEvent, { fail = false } = {}) {
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')
  if (fail) api.fail('POST', '/bookings', { status: 500 })
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await dialog.findByRole('button', { name: 'Booking…' })).toBeDisabled()
  return { dialog, element: dialogElement() as HTMLDialogElement, release }
}

test('repeated Escape while saving: the first is prevented, the browser forces the second, and the dialog comes back', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { dialog, element, release } = await savingBooking(api, user)

  const first = escapePreventable(element)
  expect(first.defaultPrevented).toBe(true)
  expect(element.open).toBe(true)

  const { cancel, fireClose } = escapeForced(element)
  expect(cancel.defaultPrevented).toBe(false) // the browser's call, not the page's
  expect(element.open).toBe(false)
  fireClose()

  // Open and modal again, still saving, still the same dialog.
  expect(element.open).toBe(true)
  expect(screen.getByRole('dialog', { name: 'Book Classroom' })).toBe(element)
  expect(dialog.getByRole('button', { name: 'Booking…' })).toBeDisabled()
  expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeDisabled()

  release()
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review, Sun 6 Dec 2026, 09:00 – 10:00.')
  expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument()
  expect(api.state.bookings).toHaveLength(1)
})

test('a failed save after a forced close is shown in the reopened dialog, which can then retry or close', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { dialog, element, release } = await savingBooking(api, user, { fail: true })
  escapeForced(element).fireClose()
  expect(element.open).toBe(true)

  release()
  // Visible: not inside a closed element.
  expect(await dialog.findByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  expect(element.open).toBe(true)
  expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeEnabled()
  expect(dialog.getByRole('button', { name: 'Close' })).toBeEnabled()

  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
  expect(api.callsTo('POST', '/bookings')).toHaveLength(2)
  expect(api.state.bookings).toHaveLength(1)
})

test('a save that fails before the browser’s close event arrives still leaves the error on screen', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { dialog, element, release } = await savingBooking(api, user, { fail: true })
  const { fireClose } = escapeForced(element)

  release()
  // Settled, failed; the element is still closed, so its contents are hidden until 'close'.
  await waitFor(() => expect(dialog.getByRole('button', { name: 'Close', hidden: true })).toBeEnabled())
  expect(element.open).toBe(false)
  expect(dialog.queryByRole('alert')).not.toBeInTheDocument() // not visible to anyone yet
  fireClose() // the close was refused when it was asked for: undone now

  expect(element.open).toBe(true)
  expect(dialog.getByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  // Closing normally works again: once, and for good.
  await user.click(dialog.getByRole('button', { name: 'Close dialog' }))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument())
  expect(api.state.bookings).toHaveLength(0)
})

test('a save that succeeds before the browser’s close event arrives: confirmed, and the dialog is not reopened', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const { element, release } = await savingBooking(api, user)
  const { fireClose } = escapeForced(element)
  const showModal = vi.spyOn(HTMLDialogElement.prototype, 'showModal')

  release()
  expect(await screen.findByRole('status')).toHaveTextContent('Booked: Design review')
  expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument() // the parent closed it
  fireClose() // arrives after the dialog was removed

  expect(showModal).not.toHaveBeenCalled()
  expect(element.open).toBe(false)
  expect(document.querySelector('dialog')).toBeNull()
  showModal.mockRestore()
})

test('the corner close button is disabled only while saving; other dialogs keep it, and close as before', async () => {
  const api = createFakeApi()
  withTwoBookings(api)
  const { user } = renderApp('/')
  const { dialog, release } = await savingBooking(api, user, { fail: true })
  expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeDisabled()
  release()
  await dialog.findByRole('alert')
  expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeEnabled()
  await user.click(dialog.getByRole('button', { name: 'Close dialog' }))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument())

  // Another dialog (booking details) does not pass closeDisabled: enabled, and Escape closes it.
  await user.click(await screen.findByRole('button', { name: /Team sync/ }))
  const details = (await screen.findByRole('dialog', { name: 'Team sync' })) as HTMLDialogElement
  expect(within(details).getByRole('button', { name: 'Close dialog' })).toBeEnabled()
  expect(escapePreventable(details).defaultPrevented).toBe(true)
  await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Team sync' })).not.toBeInTheDocument())
})

// --- The shared Dialog on its own: one onClose per request, and no reopening unless refused ---

function renderDialog(props: { closeDisabled?: boolean } = {}) {
  const onClose = vi.fn()
  const user = userEvent.setup()
  const view = render(
    <Dialog title="Example" onClose={onClose} {...props}>
      <p>Body</p>
    </Dialog>,
  )
  const element = screen.getByRole('dialog', { name: 'Example' }) as HTMLDialogElement
  return { onClose, user, element, ...view }
}

test('by default, the corner button, Escape and the backdrop each ask the parent to close exactly once', async () => {
  const { onClose, user, element } = renderDialog()
  expect(element.open).toBe(true)
  expect(screen.getByRole('button', { name: 'Close dialog' })).toBeEnabled()

  await user.click(screen.getByRole('button', { name: 'Close dialog' }))
  expect(onClose).toHaveBeenCalledTimes(1)
  expect(escapePreventable(element).defaultPrevented).toBe(true)
  expect(onClose).toHaveBeenCalledTimes(2)
  await user.click(element) // the backdrop
  expect(onClose).toHaveBeenCalledTimes(3)
  await user.click(screen.getByText('Body')) // inside: not a close
  expect(onClose).toHaveBeenCalledTimes(3)
})

test('by default, a close the browser forces asks once and is not undone: the parent decides', () => {
  const { onClose, element } = renderDialog()
  const showModal = vi.spyOn(element, 'showModal')

  const { fireClose } = escapeForced(element)
  expect(onClose).toHaveBeenCalledTimes(1) // asked on 'cancel'
  fireClose()

  expect(onClose).toHaveBeenCalledTimes(1) // not again on 'close'
  expect(showModal).not.toHaveBeenCalled()
  expect(element.open).toBe(false)
})

test('closeDisabled: the corner button is disabled, nothing asks the parent, and a forced close is undone once', async () => {
  const { onClose, user, element } = renderDialog({ closeDisabled: true })
  const close = screen.getByRole('button', { name: 'Close dialog' })
  expect(close).toBeDisabled()
  expect(close).toHaveAccessibleName('Close dialog')

  await user.click(close)
  expect(escapePreventable(element).defaultPrevented).toBe(true)
  await user.click(element)
  expect(onClose).not.toHaveBeenCalled()
  expect(element.open).toBe(true)

  const showModal = vi.spyOn(element, 'showModal')
  escapeForced(element).fireClose()
  expect(element.open).toBe(true)
  expect(showModal).toHaveBeenCalledTimes(1)
  expect(onClose).not.toHaveBeenCalled()

  // A stray second 'close' while open: no second showModal() on an open element.
  act(() => {
    element.dispatchEvent(new Event('close'))
  })
  expect(showModal).toHaveBeenCalledTimes(1)
})

test('closeDisabled turned off again: closing works as by default', async () => {
  const { onClose, user, rerender } = renderDialog({ closeDisabled: true })
  rerender(
    <Dialog title="Example" onClose={onClose} closeDisabled={false}>
      <p>Body</p>
    </Dialog>,
  )
  expect(screen.getByRole('button', { name: 'Close dialog' })).toBeEnabled()
  await user.click(screen.getByRole('button', { name: 'Close dialog' }))
  expect(onClose).toHaveBeenCalledTimes(1)
})

test('after unmounting, a late close event never reopens the dialog', () => {
  for (const closeDisabled of [false, true]) {
    const { element, unmount } = renderDialog({ closeDisabled })
    const { fireClose } = escapeForced(element) // closing refused (closeDisabled) or asked for
    const showModal = vi.spyOn(element, 'showModal')
    unmount()
    fireClose()
    expect(showModal).not.toHaveBeenCalled()
    expect(element.open).toBe(false)
  }
})

test('a page change during a save (browser Back, say) cannot undo the booking: it is saved and listed', async () => {
  // The boundary of what the dialog can protect: leaving the page removes the dialog, and its
  // confirmation with it. The booking is still made, and My Bookings is refreshed to show it.
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  const release = api.hold('POST', '/bookings')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await dialog.findByRole('button', { name: 'Booking…' })

  // A modal makes the page inert in a browser, so only a change from outside (Back) can do this;
  // the test environment lets the link stand in for it.
  await user.click(screen.getAllByRole('link', { name: 'My Bookings' })[0])
  expect(screen.queryByRole('dialog', { name: /^Book / })).not.toBeInTheDocument()
  release()

  expect(await screen.findByText('Design review')).toBeInTheDocument()
  expect(api.state.bookings).toHaveLength(1)
  expect(api.callsTo('POST', '/bookings')).toHaveLength(1)
})

// --- The chosen end time and the date --------------------------------------------------------

test('a 90-minute booking whose end is taken meanwhile is not shortened to an hour: the end must be chosen again', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  await user.selectOptions(dialog.getByLabelText('End'), '12:30 (1 h 30 min)')

  // Someone books 12:00-13:00; the times are refreshed.
  api.addBooking({ title: 'Client call', start_at: at(TODAY, '12:00'), end_at: at(TODAY, '13:00'), mine: false })
  await queryClient.invalidateQueries({ queryKey: ['availability'] })

  await waitFor(() => expect(dialog.getByLabelText('End')).toHaveDisplayValue('Choose a time'))
  expect(dialog.getByLabelText('End')).not.toHaveDisplayValue('12:00 (1 h)') // no shorter end put in its place
  expect(dialog.getByLabelText('Start')).toHaveDisplayValue('11:00') // the start is still free: kept
  expect(dialog.getByText('The time you chose is not available. Choose another time.')).toBeInTheDocument()
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  fireEvent.submit(bookingForm())
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  await user.selectOptions(dialog.getByLabelText('End'), '12:00 (1 h)')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await screen.findByRole('status')
  expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({
    start_at: '2026-12-06T08:00:00.000Z', // 11:00 in Kuwait
    end_at: '2026-12-06T09:00:00.000Z', // 12:00, as chosen
  })
})

test('the end shown with a chosen start is kept as chosen: a refresh never shortens it by itself', async () => {
  const api = createFakeApi()
  const { user, queryClient } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '11:00')
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('12:00 (1 h)') // the usual one-hour default

  api.addBooking({ title: 'Client call', start_at: at(TODAY, '11:30'), end_at: at(TODAY, '12:00'), mine: false })
  await queryClient.invalidateQueries({ queryKey: ['availability'] })

  // 11:30 would fit, but it is not what was shown when 11:00 was chosen.
  await waitFor(() => expect(dialog.getByLabelText('End')).toHaveDisplayValue('Choose a time'))
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()

  await user.selectOptions(dialog.getByLabelText('End'), '11:30 (30 min)')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await screen.findByRole('status')
  expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({
    start_at: '2026-12-06T08:00:00.000Z',
    end_at: '2026-12-06T08:30:00.000Z', // 11:30, as chosen
  })
})

test('changing the date starts afresh: no time carried over, nothing sent while it loads, then its first free time', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  await user.type(dialog.getByLabelText('Title'), 'Design review')
  await user.selectOptions(dialog.getByLabelText('Start'), '14:00')
  await user.selectOptions(dialog.getByLabelText('End'), '16:00 (2 h)') // an explicit choice today

  const release = api.hold('GET', '/availability')
  await user.clear(dialog.getByLabelText('Date'))
  await user.type(dialog.getByLabelText('Date'), '2026-12-07')
  await waitFor(() => expect(dialog.getByLabelText('Start')).toBeDisabled()) // the new date is loading
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeDisabled()
  fireEvent.submit(bookingForm())
  expect(api.callsTo('POST', '/bookings')).toHaveLength(0)

  release()
  // The opening behaviour, for the new date: its first free time and a one-hour end.
  await waitFor(() => expect(dialog.getByLabelText('Start')).toHaveDisplayValue('08:00'))
  expect(dialog.getByLabelText('End')).toHaveDisplayValue('09:00 (1 h)')
  expect(dialog.getByRole('button', { name: 'Book room' })).toBeEnabled()
  await user.click(dialog.getByRole('button', { name: 'Book room' }))
  await screen.findByRole('status')
  expect(api.callsTo('POST', '/bookings')[0].body).toMatchObject({
    start_at: '2026-12-07T05:00:00.000Z', // 08:00 in Kuwait, on the new date
    end_at: '2026-12-07T06:00:00.000Z',
  })
})

test('a rule the server rejects is shown in the server’s own words', async () => {
  const api = createFakeApi()
  const { user } = renderApp('/')
  const dialog = await openNewBooking(user)
  api.fail('POST', '/bookings', { status: 422, detail: 'A booking can be at most 120 minutes long.' })

  await user.type(dialog.getByLabelText('Title'), 'Long workshop')
  await user.click(dialog.getByRole('button', { name: 'Book room' }))

  expect(await dialog.findByRole('alert')).toHaveTextContent('A booking can be at most 120 minutes long.')
  expect(screen.getByRole('dialog', { name: 'Book Classroom' })).toBeInTheDocument()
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
  expect(await screen.findByRole('button', { name: 'Book Classroom from 13:00, Sunday 6 December 2026' })).toBeInTheDocument()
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
