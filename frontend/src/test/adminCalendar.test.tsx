/**
 * Admin → All bookings: where each booking's Google Calendar event stands (FS-7 stage A).
 * Only the states that may need someone are marked, and the list can be narrowed to them
 * by the server, so the count and the pages are those of the filtered list.
 *
 * jsdom applies no CSS: that the marks wrap on a narrow screen is checked by their
 * classes here, not by a rendered layout.
 */
import { screen, waitFor, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import type { CalendarSyncStatus } from '../api/types'
import { adminCalendarSyncMark } from '../lib/calendarSync'
import { mediaMatches } from './browserBehaviour'
import { at, createFakeApi, NOURA, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/** Signed in as an Office Administrator; sync on unless told otherwise. */
function asAdmin(sync: CalendarSyncStatus = 'synced'): FakeApi {
  const api = createFakeApi()
  api.state.employee = NOURA
  api.state.calendarSync = sync
  return api
}

function add(api: FakeApi, title: string, hour: number, calendar_sync: CalendarSyncStatus | null, cancelled = false) {
  const time = (h: number) => `${String(h).padStart(2, '0')}:00`
  api.addBooking({
    title,
    start_at: at(TODAY, time(hour)),
    end_at: at(TODAY, time(hour + 1)),
    status: cancelled ? 'cancelled' : 'confirmed',
    calendar_sync: calendar_sync ?? undefined,
  })
  if (calendar_sync === null) api.state.bookings[api.state.bookings.length - 1].calendar_sync = null
}

async function panel() {
  const region = await screen.findByRole('region', { name: 'All bookings' })
  await within(region).findAllByRole('listitem')
  return region
}

const row = (region: HTMLElement, title: string) => within(region).getByText(title, { selector: 'p' }).closest('li')!

function titles(region: HTMLElement): string[] {
  return within(region)
    .getAllByRole('listitem')
    .map((item) => item.querySelector('p')!.textContent ?? '')
}

// --- The marks ---------------------------------------------------------------------------

test('only a calendar event still updating or failed is marked, in words with an icon', async () => {
  const api = asAdmin()
  add(api, 'Synced meeting', 13, 'synced')
  add(api, 'Updating meeting', 14, 'pending')
  add(api, 'Unsynced meeting', 15, 'failed')
  add(api, 'No record meeting', 16, null)
  add(api, 'Cancelled, event left', 17, 'failed', true)
  add(api, 'Cancelled, removing', 18, 'pending', true)
  add(api, 'Cancelled, removed', 19, 'synced', true)
  renderApp('/admin')
  const region = await panel()

  const updating = within(row(region, 'Updating meeting')).getByText('Calendar updating')
  expect(updating).toHaveAttribute('data-calendar-sync', 'pending')
  expect(updating.querySelector('svg')).not.toBeNull()

  // A failure says which way it failed: the event is missing, or it was not removed.
  const missing = within(row(region, 'Unsynced meeting')).getByText('Not in calendar')
  const left = within(row(region, 'Cancelled, event left')).getByText('Calendar event not removed')
  for (const failed of [missing, left]) {
    expect(failed).toHaveAttribute('data-calendar-sync', 'failed')
    expect(failed.querySelector('svg')).not.toBeNull()
  }
  expect(row(region, 'Unsynced meeting')).not.toHaveTextContent('not removed')
  expect(row(region, 'Cancelled, event left')).not.toHaveTextContent('Not in calendar')
  expect(within(row(region, 'Cancelled, removing')).getByText('Calendar updating')).toBeInTheDocument()

  // Pending and failed differ in more than colour: other words and another icon.
  expect(updating.className).not.toBe(missing.className)
  expect(updating.querySelector('svg')!.innerHTML).not.toBe(missing.querySelector('svg')!.innerHTML)

  // Nothing is claimed where nothing needs attention or nothing is known.
  for (const title of ['Synced meeting', 'No record meeting', 'Cancelled, removed']) {
    expect(row(region, title).querySelector('[data-calendar-sync]')).toBeNull()
    expect(row(region, title)).not.toHaveTextContent(/calendar/i)
  }
  // The booking's own marks are untouched.
  expect(within(row(region, 'Cancelled, event left')).getByText('Cancelled')).toBeInTheDocument()
})

test('with sync off no booking is marked and no calendar filter is offered', async () => {
  const api = asAdmin('disabled')
  add(api, 'Plain meeting', 13, 'disabled')
  renderApp('/admin')
  const region = await panel()
  await waitFor(() => expect(api.callsTo('GET', '/health')).toHaveLength(1))

  expect(region.querySelector('[data-calendar-sync]')).toBeNull()
  expect(region).not.toHaveTextContent(/calendar/i)
  expect(within(region).queryByLabelText('Calendar')).not.toBeInTheDocument()
  // The other filters are all still there.
  for (const label of ['From', 'To', 'Room', 'Status', 'Search']) {
    expect(within(region).getByLabelText(label)).toBeInTheDocument()
  }
})

test('the calendar filter is not offered while it is unknown whether sync is on', async () => {
  const api = asAdmin()
  add(api, 'Unsynced meeting', 15, 'failed')
  api.fail('GET', '/health', { status: 500 }, 'always')
  renderApp('/admin')
  const region = await panel()
  await waitFor(() => expect(api.callsTo('GET', '/health').length).toBeGreaterThan(0))

  expect(within(region).queryByLabelText('Calendar')).not.toBeInTheDocument()
  // What the list itself was told is still shown.
  expect(within(row(region, 'Unsynced meeting')).getByText('Not in calendar')).toBeInTheDocument()
})

test('every state has a decided mark or none; an unknown one claims nothing', () => {
  expect(adminCalendarSyncMark('pending', false)).toEqual({ label: 'Calendar updating', tone: 'pending' })
  expect(adminCalendarSyncMark('pending', true)).toEqual({ label: 'Calendar updating', tone: 'pending' })
  expect(adminCalendarSyncMark('failed', false)).toEqual({ label: 'Not in calendar', tone: 'warning' })
  expect(adminCalendarSyncMark('failed', true)).toEqual({ label: 'Calendar event not removed', tone: 'warning' })
  for (const quiet of ['synced', 'disabled', null, undefined] as const) {
    expect(adminCalendarSyncMark(quiet, false)).toBeNull()
    expect(adminCalendarSyncMark(quiet, true)).toBeNull()
  }
})

test('on a phone the marks sit in a group that wraps, each label on one line', async () => {
  mediaMatches({ phone: true })
  const api = asAdmin()
  add(api, 'Cancelled, event left', 17, 'failed', true)
  renderApp('/admin')
  const region = await panel()

  const mark = within(row(region, 'Cancelled, event left')).getByText('Calendar event not removed')
  expect(mark).toHaveClass('whitespace-nowrap')
  const group = mark.parentElement!
  expect(group).toHaveClass('flex', 'flex-wrap')
  expect(group).toContainElement(within(row(region, 'Cancelled, event left')).getByText('Cancelled'))
  // The row itself wraps too, so the group drops under the title instead of squeezing it.
  expect(row(region, 'Cancelled, event left')).toHaveClass('flex-wrap')
  expect(within(row(region, 'Cancelled, event left')).getByText('Cancelled, event left')).toHaveClass('break-words')
})

// --- The filter ----------------------------------------------------------------------------

test('choosing a calendar state asks the server for it and shows its count', async () => {
  const api = asAdmin()
  add(api, 'Synced meeting', 13, 'synced')
  add(api, 'Updating meeting', 14, 'pending')
  add(api, 'Unsynced meeting', 15, 'failed')
  add(api, 'Cancelled, event left', 17, 'failed', true)
  const { user } = renderApp('/admin')
  const region = await panel()
  expect(within(region).getByText('4 found')).toBeInTheDocument()
  const filter = await within(region).findByLabelText('Calendar')
  expect(within(filter).getAllByRole('option').map((option) => option.textContent)).toEqual([
    'Any calendar state',
    'Calendar updating',
    'Calendar update failed',
  ])

  await user.selectOptions(filter, 'Calendar update failed')

  await waitFor(() => expect(titles(region)).toEqual(['Unsynced meeting', 'Cancelled, event left']))
  expect(within(region).getByText('2 found')).toBeInTheDocument()
  const last = api.callsTo('GET', '/admin/bookings').slice(-1)[0]
  expect(new URLSearchParams(last.query).get('calendar_sync')).toBe('failed')

  // Together with another filter, and back to everything.
  await user.selectOptions(within(region).getByLabelText('Status'), 'Cancelled')
  await waitFor(() => expect(titles(region)).toEqual(['Cancelled, event left']))
  await user.selectOptions(within(region).getByLabelText('Status'), 'Any status')
  await user.selectOptions(filter, 'Calendar updating')
  await waitFor(() => expect(titles(region)).toEqual(['Updating meeting']))
  await user.selectOptions(filter, 'Any calendar state')
  await waitFor(() => expect(within(region).getByText('4 found')).toBeInTheDocument())
  expect(new URLSearchParams(api.callsTo('GET', '/admin/bookings').slice(-1)[0].query).has('calendar_sync')).toBe(false)
})

test('a calendar state with no bookings says so', async () => {
  const api = asAdmin()
  add(api, 'Synced meeting', 13, 'synced')
  const { user } = renderApp('/admin')
  const region = await panel()

  await user.selectOptions(await within(region).findByLabelText('Calendar'), 'Calendar update failed')

  expect(await within(region).findByText('No bookings match these filters.')).toBeInTheDocument()
  expect(within(region).getByText('0 found')).toBeInTheDocument()
})

test('changing the calendar filter goes back to the first page; moving between pages keeps it', async () => {
  const api = asAdmin()
  // 60 bookings over three days: 30 failed, 30 synced. A page holds 25.
  for (let index = 0; index < 60; index += 1) {
    const day = `2026-12-${String(7 + Math.floor(index / 20)).padStart(2, '0')}`
    const hour = String(index % 20).padStart(2, '0')
    api.addBooking({
      title: `Meeting ${String(index).padStart(2, '0')}`,
      start_at: at(day, `${hour}:00`),
      end_at: at(day, `${hour}:30`),
      mine: false,
      calendar_sync: index % 2 === 0 ? 'failed' : 'synced',
    })
  }
  const { user } = renderApp('/admin')
  const region = await panel()
  const pages = () => within(within(region).getByRole('navigation', { name: 'Pages' }))
  const lastQuery = () => new URLSearchParams(api.callsTo('GET', '/admin/bookings').slice(-1)[0].query)

  expect(pages().getByText('1–25 of 60')).toBeInTheDocument()
  await user.click(pages().getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(pages().getByText('26–50 of 60')).toBeInTheDocument())

  // Choosing the filter on page 2 starts again at the first page of the filtered list.
  await user.selectOptions(await within(region).findByLabelText('Calendar'), 'Calendar update failed')
  await waitFor(() => expect(pages().getByText('1–25 of 30')).toBeInTheDocument())
  expect(lastQuery().get('offset')).toBe('0')
  expect(lastQuery().get('calendar_sync')).toBe('failed')
  expect(region.querySelectorAll('[data-calendar-sync="failed"]')).toHaveLength(25)

  // The next page is the rest of the filtered list, still filtered.
  await user.click(pages().getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(pages().getByText('26–30 of 30')).toBeInTheDocument())
  expect(lastQuery().get('offset')).toBe('25')
  expect(lastQuery().get('calendar_sync')).toBe('failed')
  expect(within(region).getByLabelText('Calendar')).toHaveValue('failed')
  expect(within(region).getAllByRole('listitem')).toHaveLength(5)
  expect(region.querySelectorAll('[data-calendar-sync="failed"]')).toHaveLength(5)
  expect(pages().getByRole('button', { name: 'Next' })).toBeDisabled()

  await user.click(pages().getByRole('button', { name: 'Previous' }))
  await waitFor(() => expect(pages().getByText('1–25 of 30')).toBeInTheDocument())
  expect(lastQuery().get('calendar_sync')).toBe('failed')
}, 20_000)
