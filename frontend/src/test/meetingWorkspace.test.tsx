import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { mediaMatches } from './browserBehaviour'
import { at, createFakeApi, LAYLA, NOURA, OMAR, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/**
 * The Meeting Workspace as an employee uses it. jsdom shows that the right controls
 * exist, are named, take focus and send the right requests. It cannot show how a
 * phone browser or a screen reader behaves; those need a person and a device.
 */

const LONG = { timeout: 5_000 }

function last<T>(list: T[]): T {
  return list[list.length - 1]
}

/** Layla's meeting later today (NOW is 09:00), in the HQ room. */
function meeting(api: FakeApi, fields: Partial<Parameters<FakeApi['addBooking']>[0]> = {}) {
  return api.addBooking({ title: 'Quarterly planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00'), ...fields })
}

function page(bookingId: string) {
  return `/bookings/${bookingId}/meeting`
}

function location(): string {
  return screen.getByTestId('location').textContent ?? ''
}

async function opened() {
  return screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })
}

function panel(name: string): HTMLElement {
  return screen.getByRole('region', { name })
}

function notesField(): HTMLTextAreaElement {
  return within(panel('Notes')).getByRole('textbox') as HTMLTextAreaElement
}

function notesPuts(api: FakeApi, bookingId: string) {
  return api.callsTo('PUT', `/bookings/${bookingId}/workspace/notes`)
}

// --- Getting there ------------------------------------------------------------------

test('a booking of mine offers its workspace, and opening it writes nothing', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp('/bookings')

  await user.click(await screen.findByRole('button', { name: /Quarterly planning/ }))
  const link = await within(screen.getByRole('dialog')).findByRole('link', { name: 'Prepare meeting' })
  await user.click(link)

  await opened()
  expect(location()).toBe(page(booking.id))
  expect(screen.getByText(/Only you can see this workspace/)).toBeInTheDocument()
  expect(within(panel('Agenda')).getByText(/No agenda yet/)).toBeInTheDocument()
  expect(within(panel('Decisions')).getByText('No decisions recorded.')).toBeInTheDocument()
  expect(within(panel('Action items')).getByText(/No action items/)).toBeInTheDocument()
  // An upcoming, empty meeting starts where preparation starts.
  expect(screen.getByRole('textbox', { name: 'Add a topic' })).toHaveFocus()
  expect(api.calls.filter((call) => call.path.includes('/workspace') && call.method !== 'GET')).toEqual([])
  expect(api.state.workspaces).toEqual({})
})

test('a booking with something written says so in the list and in its details', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  api.addBooking({ title: 'Nothing written', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00') })
  api.addItem(booking.id, 'decision', 'Go ahead')
  const { user } = renderApp('/bookings')

  const row = await screen.findByRole('button', { name: /Quarterly planning/ })
  expect(row).toHaveTextContent('Meeting notes')
  expect(screen.getByRole('button', { name: /Nothing written/ })).not.toHaveTextContent('Meeting notes')
  await user.click(row)

  expect(await within(screen.getByRole('dialog')).findByRole('link', { name: 'Meeting notes' })).toHaveAttribute(
    'href',
    page(booking.id),
  )
})

test('someone else’s booking offers no workspace', async () => {
  const api = createFakeApi()
  api.addBooking({ title: 'Omar’s meeting', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), mine: false })
  const { user } = renderApp('/')

  await user.click(await screen.findByRole('button', { name: /Omar’s meeting/ }))

  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).queryByRole('link')).not.toBeInTheDocument()
})

test('a workspace that is not mine and one that does not exist show the same screen', async () => {
  const api = createFakeApi()
  const theirs = api.addBooking({ title: 'Omar’s meeting', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:00'), mine: false })
  api.addItem(theirs.id, 'decision', 'Secret decision')

  const first = renderApp(page(theirs.id))
  const heading = await screen.findByRole('heading', { name: 'This meeting workspace isn’t available' })
  const shown = heading.parentElement!.textContent
  expect(screen.queryByText('Secret decision')).not.toBeInTheDocument()
  expect(screen.queryByText('Omar’s meeting')).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Go to My Bookings' })).toHaveAttribute('href', '/bookings')
  first.unmount()

  renderApp(page('00000000-0000-4000-8000-00000000dead'))
  const again = await screen.findByRole('heading', { name: 'This meeting workspace isn’t available' })
  expect(again.parentElement!.textContent).toBe(shown)
})

test('a workspace that fails to load says so and can be tried again', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  api.fail('GET', `/bookings/${booking.id}/workspace`, { status: 500 })
  const { user } = renderApp(page(booking.id))

  expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
  expect(screen.queryByRole('region', { name: 'Notes' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Try again' }))

  await opened()
})

// --- Agenda ---------------------------------------------------------------------------

test('agenda topics are added with Enter, one after another, and ticked when discussed', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const add = screen.getByRole('textbox', { name: 'Add a topic' })

  await user.type(add, 'Budget{Enter}')
  await user.type(add, 'Hiring{Enter}')

  const agenda = panel('Agenda')
  await within(agenda).findByRole('checkbox', { name: 'Discussed: Hiring' })
  expect(add).toHaveFocus()
  expect(add).toHaveValue('')
  expect(within(agenda).getByText('0 of 2 discussed')).toBeInTheDocument()

  await user.click(within(agenda).getByRole('checkbox', { name: 'Discussed: Budget' }))

  expect(await within(agenda).findByText('1 of 2 discussed')).toBeInTheDocument()
  expect(api.state.workspaces[booking.id].items.map((item) => [item.text, item.state])).toEqual([
    ['Budget', 'done'],
    ['Hiring', 'open'],
  ])
})

test('a topic is renamed in place, moved with buttons or Alt+arrows, and deleted in two steps', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  for (const topic of ['One', 'Two', 'Three']) api.addItem(booking.id, 'agenda', topic)
  const { user } = renderApp(page(booking.id))
  await opened()
  const agenda = panel('Agenda')
  const order = () => api.state.workspaces[booking.id].items.map((item) => item.text)

  await user.click(within(agenda).getByRole('button', { name: 'Edit: Two' }))
  const field = within(agenda).getByRole('textbox', { name: 'Agenda topic' })
  await user.clear(field)
  await user.type(field, 'Second{Enter}')
  await within(agenda).findByRole('button', { name: 'Edit: Second' })

  await user.click(within(agenda).getByRole('button', { name: 'Move down: One' }))
  await waitFor(() => expect(order()).toEqual(['Second', 'One', 'Three']))
  expect(within(agenda).getByRole('button', { name: 'Move up: Second' })).toBeDisabled()

  const three = within(agenda).getByRole('button', { name: 'Edit: Three' })
  three.focus()
  await user.keyboard('{Alt>}{ArrowUp}{/Alt}')
  await waitFor(() => expect(order()).toEqual(['Second', 'Three', 'One']))
  await waitFor(() => expect(within(agenda).getByRole('button', { name: 'Edit: Three' })).toHaveFocus())

  // The first press only asks; Keep withdraws the question.
  await user.click(within(agenda).getByRole('button', { name: 'Delete: One' }))
  await user.click(within(agenda).getByRole('button', { name: 'Keep' }))
  expect(order()).toContain('One')
  await user.click(within(agenda).getByRole('button', { name: 'Delete: One' }))
  await user.click(within(agenda).getByRole('button', { name: 'Delete: One' }))
  await waitFor(() => expect(order()).toEqual(['Second', 'Three']))
  expect(within(agenda).queryByText('One')).not.toBeInTheDocument()
})

test('a topic that could not be saved stays on screen and is sent again with the same id', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const items = `/bookings/${booking.id}/workspace/items`
  api.fail('POST', items, 'network')
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.type(screen.getByRole('textbox', { name: 'Add a topic' }), 'Office move{Enter}')

  const agenda = panel('Agenda')
  expect(await within(agenda).findByText(/Not saved\./)).toBeInTheDocument()
  expect(within(agenda).getByText('Office move')).toBeInTheDocument()
  await user.click(within(agenda).getByRole('button', { name: 'Try again' }))

  await within(agenda).findByRole('checkbox', { name: 'Discussed: Office move' })
  const [first, second] = api.callsTo('POST', items)
  expect((second.body as { id: string }).id).toBe((first.body as { id: string }).id)
  expect(api.state.workspaces[booking.id].items).toHaveLength(1)
})

test('a change the server refuses is reported and not shown as made', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const item = api.addItem(booking.id, 'agenda', 'Budget')
  api.fail('PATCH', `/bookings/${booking.id}/workspace/items/${item.id}`, { status: 500 })
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.click(within(panel('Agenda')).getByRole('checkbox', { name: 'Discussed: Budget' }))

  expect(await within(panel('Agenda')).findByRole('alert')).toHaveTextContent('That change was not saved.')
  expect(within(panel('Agenda')).getByRole('checkbox', { name: 'Discussed: Budget' })).not.toBeChecked()
})

// --- Notes: saving by themselves ---------------------------------------------------------

test('notes save by themselves a moment after typing stops, with no Save button', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const notes = panel('Notes')
  expect(within(notes).queryByRole('button', { name: /save/i })).not.toBeInTheDocument()
  // The field keeps the app's focus outline (it was once switched off here).
  expect(notesField().className).not.toMatch(/outline-none/)

  await user.type(notesField(), 'Revenue is up 4%.')

  expect(within(notes).getByText('Unsaved changes')).toBeInTheDocument()
  expect(notesPuts(api, booking.id)).toHaveLength(0) // not on every keystroke
  expect(await within(notes).findByText(/^Saved at \d\d:\d\d$/, {}, LONG)).toBeInTheDocument()
  expect(notesPuts(api, booking.id).map((call) => call.body)).toEqual([{ notes: 'Revenue is up 4%.', base_version: 0 }])
  expect(api.state.workspaces[booking.id].notes).toBe('Revenue is up 4%.')
})

test('leaving the field and Ctrl+S both save at once, each over the version before', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.type(notesField(), 'First')
  await user.tab()
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('First'))

  await user.type(notesField(), ' and second')
  await user.keyboard('{Control>}s{/Control}')
  await waitFor(() => expect(api.state.workspaces[booking.id].notes).toBe('First and second'))

  expect(notesPuts(api, booking.id).map((call) => (call.body as { base_version: number }).base_version)).toEqual([0, 1])
  // A save that was asked for is said aloud; the routine ones are only shown.
  expect(await within(panel('Notes')).findByRole('status')).toHaveTextContent(/^Notes saved at/)
  expect(notesField()).toHaveValue('First and second')
})

test('typing that continues while a save is on its way is saved too, in order', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const release = api.hold('PUT', `/bookings/${booking.id}/workspace/notes`)

  await user.type(notesField(), 'One')
  await user.tab()
  await within(panel('Notes')).findByText('Saving…')
  await user.type(notesField(), ' two')
  release()

  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('One two'), LONG)
  expect(notesPuts(api, booking.id).map((call) => call.body)).toEqual([
    { notes: 'One', base_version: 0 },
    { notes: 'One two', base_version: 1 },
  ])
  expect(notesField()).toHaveValue('One two')
})

test('a failed save keeps every character, says so, and saves on Try again', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const url = `/bookings/${booking.id}/workspace/notes`
  api.fail('PUT', url, 'network', 'always')
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.type(notesField(), 'Important point')
  await user.tab()

  const alert = await within(panel('Notes')).findByRole('alert')
  expect(alert).toHaveTextContent('Notes not saved. Your text is still here.')
  expect(notesField()).toHaveValue('Important point')
  expect(within(panel('Notes')).getByText('Not saved')).toBeInTheDocument()
  // Typing on is still possible, and nothing typed is dropped.
  await user.type(notesField(), ' and more')
  expect(notesField()).toHaveValue('Important point and more')

  api.recover('PUT', url)
  await user.click(within(panel('Notes')).getByRole('button', { name: 'Try again' }))

  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('Important point and more'))
  await waitFor(() => expect(within(panel('Notes')).queryByRole('alert')).not.toBeInTheDocument())
  expect(notesField()).toHaveValue('Important point and more')
})

test('a save whose answer was lost is sent again unchanged and counted once', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const url = `/bookings/${booking.id}/workspace/notes`
  const { user } = renderApp(page(booking.id))
  await opened()
  await user.type(notesField(), 'Sent twice')
  // The server saves it, but the browser never hears back.
  api.workspace(booking.id).notes = 'Sent twice'
  api.workspace(booking.id).version = 1
  api.fail('PUT', url, 'timeout')

  await user.tab()
  await within(panel('Notes')).findByRole('alert')
  await user.click(within(panel('Notes')).getByRole('button', { name: 'Try again' }))

  await waitFor(() => expect(within(panel('Notes')).queryByRole('alert')).not.toBeInTheDocument())
  expect(api.state.workspaces[booking.id]).toMatchObject({ notes: 'Sent twice', version: 1 })
  expect(within(panel('Notes')).queryByText(/another tab/)).not.toBeInTheDocument()
})

test('notes changed in another tab are never overwritten silently: I choose which to keep', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  Object.assign(api.workspace(booking.id), { notes: 'Original', version: 1 })
  const { user } = renderApp(page(booking.id))
  await opened()
  await waitFor(() => expect(notesField()).toHaveValue('Original'))

  // Another tab saves first.
  Object.assign(api.workspace(booking.id), { notes: 'From the other tab', version: 2 })
  await user.type(notesField(), ' plus mine')
  await user.tab()

  const notes = panel('Notes')
  expect(await within(notes).findByText(/changed in another tab or on another device/)).toBeInTheDocument()
  expect(notesField()).toHaveValue('Original plus mine')
  expect(api.state.workspaces[booking.id].notes).toBe('From the other tab') // untouched

  await user.click(within(notes).getByRole('button', { name: 'Keep my version' }))

  await waitFor(() => expect(api.state.workspaces[booking.id].notes).toBe('Original plus mine'))
  expect(last(notesPuts(api, booking.id)).body).toEqual({ notes: 'Original plus mine', base_version: 2 })
  await waitFor(() => expect(within(notes).queryByText(/changed in another tab/)).not.toBeInTheDocument())
})

test('after a conflict I can take the other version instead, and mine is not sent', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  Object.assign(api.workspace(booking.id), { notes: 'Original', version: 1 })
  const { user } = renderApp(page(booking.id))
  await opened()
  await waitFor(() => expect(notesField()).toHaveValue('Original'))
  Object.assign(api.workspace(booking.id), { notes: 'From the other tab', version: 2 })
  await user.type(notesField(), ' plus mine')
  await user.tab()
  const sent = () => notesPuts(api, booking.id).length

  await user.click(await within(panel('Notes')).findByRole('button', { name: 'Load the other version' }))

  expect(notesField()).toHaveValue('From the other tab')
  const before = sent()
  await user.type(notesField(), '!')
  await user.tab()
  await waitFor(() => expect(api.state.workspaces[booking.id].notes).toBe('From the other tab!'))
  expect(last(notesPuts(api, booking.id)).body).toEqual({ notes: 'From the other tab!', base_version: 2 })
  expect(sent()).toBe(before + 1)
})

// --- Notes: not leaving with unsaved text ------------------------------------------------

test('moving to another page saves unsaved notes first, then goes', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()

  fireEvent.change(notesField(), { target: { value: 'Typed just before leaving' } })
  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Room Schedule' }))

  await waitFor(() => expect(location()).toBe('/'))
  expect(api.state.workspaces[booking.id].notes).toBe('Typed just before leaving')
})

test('moving away is stopped while notes cannot be saved: stay, or leave knowingly', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  api.fail('PUT', `/bookings/${booking.id}/workspace/notes`, 'network', 'always')
  const { user } = renderApp(page(booking.id))
  await opened()
  const schedule = () => within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Room Schedule' })

  fireEvent.change(notesField(), { target: { value: 'Not saved yet' } })
  await user.click(schedule())

  const dialog = await screen.findByRole('dialog', { name: 'Your notes are not saved' })
  expect(location()).toBe(page(booking.id))
  expect(within(dialog).getByRole('button', { name: 'Stay on this page' })).toHaveFocus()
  await user.click(within(dialog).getByRole('button', { name: 'Stay on this page' }))
  expect(location()).toBe(page(booking.id))
  expect(notesField()).toHaveValue('Not saved yet')

  // Browser Back is held in the same way.
  await user.click(schedule())
  const again = await screen.findByRole('dialog', { name: 'Your notes are not saved' })
  await user.click(within(again).getByRole('button', { name: 'Leave without saving' }))

  await waitFor(() => expect(location()).toBe('/'))
  expect(api.state.workspaces[booking.id]).toBeUndefined()
})

test('with nothing unsaved, moving away is not held and nothing is sent', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  Object.assign(api.workspace(booking.id), { notes: 'Already saved', version: 3 })
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'My Bookings' }))

  await waitFor(() => expect(location()).toBe('/bookings'))
  expect(notesPuts(api, booking.id)).toHaveLength(0)
})

test('closing or reloading the tab is questioned only while notes are unsaved', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const closing = () => {
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    return event.defaultPrevented
  }
  expect(closing()).toBe(false)

  fireEvent.change(notesField(), { target: { value: 'Unsaved' } })
  expect(closing()).toBe(true)

  await user.tab()
  notesField().blur()
  await waitFor(() => expect(api.state.workspaces[booking.id]?.notes).toBe('Unsaved'))
  await waitFor(() => expect(closing()).toBe(false))
})

test('a session that ends is not held on the page by unsaved notes', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  renderApp(page(booking.id))
  await opened()

  api.expireSession()
  fireEvent.change(notesField(), { target: { value: 'Typed as the session ended' } })
  act(() => notesField().blur())
  fireEvent.blur(notesField())

  await waitFor(() => expect(location()).toMatch(/^\/login/), LONG)
  expect(screen.queryByText('Typed as the session ended')).not.toBeInTheDocument()
})

// --- Decisions and action items --------------------------------------------------------

test('a decision is recorded with Enter and stamped with when', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.type(screen.getByRole('textbox', { name: 'Add a decision' }), 'Keep the budget{Enter}')

  const decisions = panel('Decisions')
  expect(await within(decisions).findByRole('button', { name: 'Edit: Keep the budget' })).toBeInTheDocument()
  expect(within(decisions).getByText(/^Recorded Sun 6 Dec 2026, 09:00$/)).toBeInTheDocument()
  expect(api.state.workspaces[booking.id].items[0]).toMatchObject({ kind: 'decision', text: 'Keep the budget' })
})

test('an action is assigned by searching a name, and says what the assignee will see', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')

  await user.type(within(actions).getByRole('textbox', { name: 'New action item' }), 'Send the minutes')
  const owner = within(actions).getByRole('combobox', { name: /Owner/ })
  await user.click(owner)
  // Before typing: only "Me", and a hint. No list of colleagues to browse.
  expect(within(actions).getAllByRole('option').map((option) => option.textContent)).toEqual(['Me'])
  expect(within(actions).getByText('Type two letters of a name to find someone else.')).toBeInTheDocument()
  await user.type(owner, 'o')
  expect(api.callsTo('GET', '/employees/search')).toHaveLength(0)

  await user.type(owner, 'm')
  const option = await within(actions).findByRole('option', { name: OMAR.full_name })
  await user.keyboard('{Enter}')
  expect(option).not.toBeInTheDocument()
  // The keyboard keeps its place: focus moves to the control that replaced the field.
  await waitFor(() =>
    expect(within(actions).getByRole('button', { name: `Change owner, currently ${OMAR.full_name}` })).toHaveFocus(),
  )

  const notice = actions.querySelector('[data-sharing-notice]')!
  expect(notice).toHaveTextContent(
    `${OMAR.full_name} will see this action and the meeting’s title, date, room and your name. Nothing else from this workspace.`,
  )
  await user.type(within(actions).getByLabelText(/Due date/), '2026-12-10')
  await user.click(within(actions).getByRole('button', { name: `Add and assign to ${OMAR.full_name}` }))

  await within(actions).findByRole('checkbox', { name: 'Done: Send the minutes' })
  expect(api.state.workspaces[booking.id].items[0]).toMatchObject({
    kind: 'action',
    text: 'Send the minutes',
    assignee_id: OMAR.id,
    due_on: '2026-12-10',
  })
  expect(within(actions).getByText(OMAR.full_name)).toBeInTheDocument()
  expect(within(actions).getByText('Due Thursday 10 December')).toBeInTheDocument()
  // Only id and name ever came back from the search.
  expect(within(actions).queryByText(OMAR.email)).not.toBeInTheDocument()
})

test('the name search says when nobody matches and when searches have run out', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')
  const owner = within(actions).getByRole('combobox', { name: /Owner/ })

  await user.type(owner, 'zz')
  expect(await within(actions).findByText('No active employee matches.')).toBeInTheDocument()

  api.state.searchesLeft = 0
  await user.clear(owner)
  await user.type(owner, 'no')
  expect(await within(actions).findByText('Too many searches. Try again in a few minutes.')).toBeInTheDocument()
  expect(within(actions).queryByRole('option')).not.toBeInTheDocument()
})

test('an action for myself is added without a sharing notice', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')

  await user.type(within(actions).getByRole('textbox', { name: 'New action item' }), 'Call the landlord')
  await user.click(within(actions).getByRole('combobox', { name: /Owner/ }))
  await user.click(within(actions).getByRole('option', { name: 'Me' }))
  expect(actions.querySelector('[data-sharing-notice]')).toBeNull()
  await user.click(within(actions).getByRole('button', { name: 'Add action' }))

  await within(actions).findByRole('checkbox', { name: 'Done: Call the landlord' })
  expect(api.state.workspaces[booking.id].items[0].assignee_id).toBe(LAYLA.id)
})

test('an action is completed with its checkbox, and its state is said in words', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const item = api.addItem(booking.id, 'action', 'Send the minutes', { assignee_id: OMAR.id, due_on: '2026-12-01' })
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')
  // Overdue is words, not only a colour.
  expect(within(actions).getByText('Overdue since Tuesday 1 December')).toBeInTheDocument()

  await user.click(within(actions).getByRole('checkbox', { name: 'Done: Send the minutes' }))

  expect(await within(actions).findByText('Done')).toBeInTheDocument()
  expect(within(actions).queryByText(/Overdue/)).not.toBeInTheDocument()
  expect(api.state.workspaces[booking.id].items.find((i) => i.id === item.id)!.state).toBe('done')
})

test('reassigning says who gains and who loses sight of the action before it is saved', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  const item = api.addItem(booking.id, 'action', 'Send the minutes', { assignee_id: OMAR.id })
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')

  await user.click(within(actions).getByRole('button', { name: 'Edit: Send the minutes' }))
  await user.click(within(actions).getByRole('button', { name: /Change owner, currently Omar/ }))
  const owner = within(actions).getAllByRole('combobox', { name: /Owner/ })[0]
  await user.type(owner, 'no')
  await user.click(await within(actions).findByRole('option', { name: NOURA.full_name }))

  expect(actions.querySelector('[data-sharing-notice]')).toHaveTextContent(
    `${NOURA.full_name} will see this action`,
  )
  expect(actions.querySelector('[data-sharing-notice]')).toHaveTextContent(`${OMAR.full_name} will no longer see it.`)
  expect(api.state.workspaces[booking.id].items[0].assignee_id).toBe(OMAR.id) // nothing sent yet
  await user.click(within(actions).getByRole('button', { name: 'Reassign and save' }))

  await waitFor(() => expect(api.state.workspaces[booking.id].items[0].assignee_id).toBe(NOURA.id))
  expect(last(api.callsTo('PATCH', `/bookings/${booking.id}/workspace/items/${item.id}`)).body).toEqual({
    assignee_id: NOURA.id,
  })
})

test('an owner who can no longer sign in is marked, and the action can be reassigned or dropped', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  api.addItem(booking.id, 'action', 'Update the seating plan', { assignee_id: OMAR.id })
  api.state.inactive.push(OMAR.id)
  const { user } = renderApp(page(booking.id))
  await opened()
  const actions = panel('Action items')

  expect(within(actions).getByText(`${OMAR.full_name} (no longer active)`)).toBeInTheDocument()
  await user.click(within(actions).getByRole('button', { name: 'Edit: Update the seating plan' }))
  await user.click(within(actions).getByRole('button', { name: 'Won’t do' }))

  expect(await within(actions).findByText('Won’t do')).toBeInTheDocument()
  expect(within(actions).getByRole('checkbox', { name: 'Done: Update the seating plan' })).toBeDisabled()
})

test('a cancelled booking keeps its workspace to read, and only follow-ups can change', async () => {
  const api = createFakeApi()
  const booking = meeting(api, { status: 'cancelled' })
  Object.assign(api.workspace(booking.id), { notes: 'What we had planned', version: 1 })
  api.addItem(booking.id, 'agenda', 'Budget')
  api.addItem(booking.id, 'decision', 'Postpone')
  api.addItem(booking.id, 'action', 'Tell the team', { assignee_id: LAYLA.id })
  const { user } = renderApp(page(booking.id))
  await opened()

  expect(screen.getByText(/This booking was cancelled\. The workspace is kept/)).toBeInTheDocument()
  expect(screen.getByText('Cancelled')).toBeInTheDocument()
  expect(notesField()).toHaveValue('What we had planned')
  expect(notesField()).toHaveAttribute('readonly')
  for (const name of ['Add a topic', 'Add a decision', 'New action item']) {
    expect(screen.queryByRole('textbox', { name })).not.toBeInTheDocument()
  }
  expect(screen.getByRole('checkbox', { name: 'Discussed: Budget' })).toBeDisabled()
  expect(screen.queryByRole('button', { name: /^Delete/ })).not.toBeInTheDocument()

  await user.click(screen.getByRole('checkbox', { name: 'Done: Tell the team' }))

  await waitFor(() => expect(last(api.state.workspaces[booking.id].items).state).toBe('done'))
})

test('copy summary puts the decisions and actions on the clipboard as plain text', async () => {
  const api = createFakeApi()
  const booking = meeting(api)
  Object.assign(api.workspace(booking.id), { notes: 'Private notes stay out of the summary', version: 1 })
  api.addItem(booking.id, 'decision', 'Keep the budget')
  api.addItem(booking.id, 'action', 'Send the minutes', { assignee_id: OMAR.id, due_on: '2026-12-10' })
  const { user } = renderApp(page(booking.id))
  await opened()

  await user.click(screen.getAllByRole('button', { name: 'Copy summary' })[0])

  expect(await screen.findAllByText('Decisions and action items copied.')).not.toHaveLength(0)
  expect(await navigator.clipboard.readText()).toBe(
    [
      'Quarterly planning: Sunday 6 December 2026, Classroom',
      '',
      'Decisions',
      '- Keep the budget',
      '',
      'Action items',
      `- Send the minutes: ${OMAR.full_name}, due thursday 10 december`,
    ].join('\n'),
  )
})

// --- A phone ------------------------------------------------------------------------------

test('on a phone one section shows at a time, and unsaved notes survive switching', async () => {
  mediaMatches({ phone: true })
  const api = createFakeApi()
  const booking = meeting(api, { start_at: at(TODAY, '08:30'), end_at: at(TODAY, '10:00') }) // happening now
  api.addItem(booking.id, 'agenda', 'Budget')
  api.fail('PUT', `/bookings/${booking.id}/workspace/notes`, 'network', 'always')
  const { user } = renderApp(page(booking.id))
  await opened()
  const sections = screen.getByRole('group', { name: 'Sections' })
  const pressed = () =>
    within(sections)
      .getAllByRole('button')
      .filter((button) => button.getAttribute('aria-pressed') === 'true')
      .map((button) => button.textContent)

  // A meeting that has started opens on its notes.
  expect(pressed()).toEqual(['Notes'])
  expect(screen.getByText('Happening now')).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Agenda' })).not.toBeInTheDocument()
  expect(within(sections).getAllByRole('button').map((button) => button.textContent)).toEqual([
    'Agenda1',
    'Notes',
    'Decisions0',
    'Actions0',
  ])

  fireEvent.change(notesField(), { target: { value: 'Typed on a phone' } })
  await user.click(within(sections).getByRole('button', { name: /Agenda/ }))

  expect(screen.getByRole('region', { name: 'Agenda' })).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Decisions' })).not.toBeInTheDocument()
  // The save state stays visible from another section.
  expect(within(sections).getByText('(unsaved)')).toBeInTheDocument()
  expect(await within(sections).findByText('(not saved)', {}, LONG)).toBeInTheDocument()
  await user.click(within(sections).getByRole('button', { name: /Notes/ }))
  expect(notesField()).toHaveValue('Typed on a phone')
  // Every section button is a full-height touch target.
  for (const button of within(sections).getAllByRole('button')) expect(button).toHaveClass('h-11')
})

test('on a phone the bottom bar carries the new section with a short label', async () => {
  mediaMatches({ phone: true })
  createFakeApi()
  renderApp('/actions')

  const nav = await screen.findByRole('navigation', { name: 'Main' })
  expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual(['Schedule', 'Bookings', 'Actions'])
  expect(within(nav).getByRole('link', { name: 'My Actions' })).toHaveAttribute('aria-current', 'page')
  expect(within(nav).getByRole('link', { name: 'My Bookings' })).toBeInTheDocument()
})
