import { screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { at, createFakeApi, LAYLA, NOURA, OMAR, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

const PRIVATE_NOTES = 'Omar’s private notes'

/** A meeting of Omar's with a task for Layla, and a meeting of Layla's with tasks for others. */
function withActions(api: FakeApi) {
  const omars = api.addBooking({
    title: 'Vendor review',
    start_at: at('2026-12-03', '10:00'),
    end_at: at('2026-12-03', '11:00'),
    mine: false,
  })
  Object.assign(api.workspace(omars.id), { notes: PRIVATE_NOTES, version: 1 })
  api.addItem(omars.id, 'decision', 'Omar’s private decision')
  api.addItem(omars.id, 'action', 'Someone else’s task', { assignee_id: NOURA.id })
  const overdue = api.addItem(omars.id, 'action', 'Send the comparison', { assignee_id: LAYLA.id, due_on: '2026-12-04' })
  const mine = api.addBooking({ title: 'Quarterly planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  api.addItem(mine.id, 'action', 'Call the landlord', { assignee_id: LAYLA.id, due_on: '2026-12-09' })
  api.addItem(mine.id, 'action', 'Arrange the interview', { assignee_id: OMAR.id, due_on: '2026-12-10' })
  api.addItem(mine.id, 'action', 'Share the plan', { assignee_id: NOURA.id, state: 'done' })
  return { omars, mine, overdue }
}

test('my actions show what I owe with its meeting’s title, date, room and booker, and nothing more', async () => {
  const api = createFakeApi()
  withActions(api)
  renderApp('/actions')

  const list = await screen.findByRole('list', { name: 'Assigned to me' })
  const rows = within(list).getAllByRole('listitem')
  expect(rows).toHaveLength(2)
  expect(rows[0]).toHaveTextContent('Send the comparison')
  expect(rows[0]).toHaveTextContent('Overdue since Friday 4 December')
  expect(rows[0]).toHaveTextContent(`From Vendor review, Thursday 3 December 2026, Classroom, booked by ${OMAR.full_name}`)
  // No way into someone else's meeting, and none of its content.
  expect(within(rows[0]).queryByRole('link')).not.toBeInTheDocument()
  expect(rows[1]).toHaveTextContent('Call the landlord')
  expect(rows[1]).toHaveTextContent('Due Wednesday 9 December')
  expect(rows[1]).toHaveTextContent('booked by you')
  expect(within(rows[1]).getByRole('link', { name: 'Open meeting' })).toBeInTheDocument()
  for (const hidden of [PRIVATE_NOTES, 'Omar’s private decision', 'Someone else’s task', 'Arrange the interview']) {
    expect(screen.queryByText(hidden)).not.toBeInTheDocument()
  }
  expect(api.calls.some((call) => call.path.includes('/workspace'))).toBe(false)
})

test('the tab shows how many open actions are mine, also to screen readers', async () => {
  const api = createFakeApi()
  withActions(api)
  renderApp('/')

  const link = await screen.findByRole('link', { name: 'My Actions, 2 open' })
  expect(link.querySelector('[data-open-actions]')).toHaveTextContent('2')
})

test('with nothing open the tab shows no count', async () => {
  createFakeApi()
  renderApp('/')

  expect(await screen.findByRole('link', { name: 'My Actions' })).toBeInTheDocument()
  expect(document.querySelector('[data-open-actions]')).toBeNull()
})

test('I mark my action done and open again; only its state is sent', async () => {
  const api = createFakeApi()
  const { overdue } = withActions(api)
  const { user } = renderApp('/actions')
  const box = await screen.findByRole('checkbox', { name: 'Done: Send the comparison' })

  await user.click(box)

  await waitFor(() => expect(box).toBeChecked())
  const list = screen.getByRole('list', { name: 'Assigned to me' })
  expect(within(list).getByText('Done')).toBeInTheDocument()
  expect(within(list).queryByText(/Overdue/)).not.toBeInTheDocument()
  expect(api.callsTo('PATCH', `/action-items/${overdue.id}/status`).map((call) => call.body)).toEqual([{ state: 'done' }])
  expect(await screen.findByRole('link', { name: 'My Actions, 1 open' })).toBeInTheDocument()

  await user.click(box)
  await waitFor(() => expect(box).not.toBeChecked())
})

test('an action that was reassigned meanwhile disappears with an explanation', async () => {
  const api = createFakeApi()
  const { omars, overdue } = withActions(api)
  const { user } = renderApp('/actions')
  const box = await screen.findByRole('checkbox', { name: 'Done: Send the comparison' })
  // Omar gives it to Noura while Layla's page is open.
  api.state.workspaces[omars.id].items.find((item) => item.id === overdue.id)!.assignee_id = NOURA.id

  await user.click(box)

  expect(await screen.findByRole('alert')).toHaveTextContent('could not be updated')
  await waitFor(() => expect(screen.queryByText('Send the comparison')).not.toBeInTheDocument())
})

test('an action its organiser dropped is shown as "won’t do" and cannot be ticked', async () => {
  const api = createFakeApi()
  const { omars, overdue } = withActions(api)
  api.state.workspaces[omars.id].items.find((item) => item.id === overdue.id)!.state = 'dropped'
  renderApp('/actions')

  const box = await screen.findByRole('checkbox', { name: 'Done: Send the comparison' })
  expect(box).toBeDisabled()
  expect(screen.getByText('Won’t do')).toBeInTheDocument()
  expect(screen.queryByText(/Overdue/)).not.toBeInTheDocument()
})

test('assigned by me lists what others owe me, with a way back to my meeting', async () => {
  const api = createFakeApi()
  const { mine } = withActions(api)
  api.state.inactive.push(NOURA.id)
  const { user } = renderApp('/actions')

  await user.click(await screen.findByRole('button', { name: 'Assigned by me' }))

  const list = await screen.findByRole('list', { name: 'Assigned by me' })
  const rows = within(list).getAllByRole('listitem')
  expect(rows.map((row) => row.textContent)).toEqual([
    expect.stringContaining('Arrange the interview'),
    expect.stringContaining('Share the plan'),
  ])
  expect(rows[0]).toHaveTextContent(OMAR.full_name)
  expect(rows[0]).toHaveTextContent('Open')
  expect(rows[0]).toHaveTextContent('Due Thursday 10 December')
  expect(rows[1]).toHaveTextContent(`${NOURA.full_name} (no longer active)`)
  expect(rows[1]).toHaveTextContent('Done')
  // My own task is not something I assigned to someone else.
  expect(within(list).queryByText('Call the landlord')).not.toBeInTheDocument()
  expect(screen.getByTestId('location')).toHaveTextContent('/actions?view=by-me')

  await user.click(within(rows[0]).getByRole('link', { name: 'Open meeting' }))
  expect(await screen.findByRole('heading', { level: 1, name: 'Quarterly planning' })).toBeInTheDocument()
  expect(screen.getByTestId('location')).toHaveTextContent(`/bookings/${mine.id}/meeting`)
})

test('both views say so when they are empty', async () => {
  createFakeApi()
  const { user } = renderApp('/actions')

  expect(await screen.findByText('Nothing is assigned to you.')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Assigned by me' }))
  expect(await screen.findByText('You haven’t assigned anything to anyone.')).toBeInTheDocument()
})

test('a list that fails to load says so and can be tried again', async () => {
  const api = createFakeApi()
  withActions(api)
  api.fail('GET', '/action-items/assigned-to-me', { status: 500 })
  const { user } = renderApp('/actions')

  expect(await screen.findByRole('alert')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByRole('list', { name: 'Assigned to me' })).toBeInTheDocument()
})

test('signing out drops everything cached about workspaces and actions', async () => {
  const api = createFakeApi()
  const { mine } = withActions(api)
  Object.assign(api.workspace(mine.id), { notes: 'Layla’s confidential notes', version: 1 })
  const { user, queryClient } = renderApp(`/bookings/${mine.id}/meeting`)
  await screen.findByDisplayValue('Layla’s confidential notes')
  const cached = () => queryClient.getQueryCache().getAll().map((query) => String(query.queryKey[0]))
  expect(cached()).toEqual(expect.arrayContaining(['workspace', 'action-items']))

  await user.click(screen.getByRole('button', { name: /Log out/ }))

  await screen.findByLabelText('Work email')
  expect(cached().filter((key) => key !== 'session')).toEqual([])
  expect(screen.queryByDisplayValue('Layla’s confidential notes')).not.toBeInTheDocument()
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0)
})
