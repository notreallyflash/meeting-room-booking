import { fireEvent, screen, within } from '@testing-library/react'
import { expect, onTestFinished, test } from 'vitest'
import type { Room } from '../api/types'
import { at, createFakeApi, HUDDLE_ROOM, MEETING_ROOM, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

/*
 * The Day calendar with many rooms. jsdom lays nothing out (every width is 0, which keeps
 * the page-scrolling layout), so these tests give the calendar a width; the real layout,
 * scrolling and pinning are checked in the browser by the UX capture.
 */

/** The calendar (a <section>) is `px` wide; everything else stays unmeasured. */
function calendarWidth(px: number) {
  const original = Object.getOwnPropertyDescriptor(Element.prototype, 'clientWidth')!
  Object.defineProperty(Element.prototype, 'clientWidth', {
    configurable: true,
    get(this: Element) {
      return this.tagName === 'SECTION' ? px : 0
    },
  })
  onTestFinished(() => {
    Object.defineProperty(Element.prototype, 'clientWidth', original)
  })
}

/** Rooms on top of the HQ room, up to `count`, and a booking of yours in the last one. */
function withRooms(api: FakeApi, count: number) {
  const extra: Room[] = [MEETING_ROOM, HUDDLE_ROOM]
  for (let index = 0; api.state.rooms.length + extra.length < count; index++) {
    extra.push({ ...HUDDLE_ROOM, id: `c0000000-0000-4000-8000-00000000000${index}`, name: `Room ${index + 1}` })
  }
  api.state.rooms.push(...extra.slice(0, count - 1).map((room) => ({ ...room })))
  const last = api.state.rooms[api.state.rooms.length - 1]
  api.addBooking({ title: 'Design review', start_at: at(TODAY, '15:00'), end_at: at(TODAY, '16:30'), room_id: last.id })
}

function calendar() {
  return screen.getByRole('region', { name: 'Room calendar' })
}

async function loaded() {
  await screen.findByRole('list', { name: 'Legend' })
}

test('eight rooms that do not fit become a scroll area with 168px columns and a note saying so', async () => {
  calendarWidth(720) // 56 + 8 × 168 = 1400 needed
  const api = createFakeApi()
  withRooms(api, 8)
  renderApp('/')
  await loaded()

  const section = calendar()
  const note = within(section).getByText('8 rooms. Scroll sideways to see them all; the arrow keys also move between rooms.')
  expect(section).toHaveAttribute('aria-describedby', note.id)
  const area = section.querySelector<HTMLElement>('[data-calendar-scroll]')!
  expect(area).toHaveClass('overflow-auto', 'scrollbar-visible')
  // Header and body: the axis, then eight columns of at least 168px, together at least 1400px wide.
  const [head, body] = [...area.children] as HTMLElement[]
  for (const grid of [head, body]) {
    expect(grid.style.gridTemplateColumns).toBe('56px repeat(8, minmax(168px, 1fr))')
    expect(grid.style.minWidth).toBe('1400px')
  }
  expect(head).toHaveClass('sticky', 'top-0') // pinned to the top of the scroll area
  expect(head.firstElementChild).toHaveClass('sticky', 'left-0') // the "Time" cell
  expect(body.firstElementChild).toHaveClass('sticky', 'left-0') // the time axis
  // Booking titles pin below the room headers of the scroll area, not the page's.
  expect(area.style.getPropertyValue('--grid-top')).toMatch(/^\d+px$/)
  // Every room is still there, with its booking's title, time and "Yours".
  expect(within(section).getAllByRole('group')).toHaveLength(8)
  const own = within(section).getByRole('button', { name: /Design review/ })
  expect(own).toHaveTextContent('Design review')
  expect(own).toHaveTextContent('15:00 – 16:30')
  expect(own).toHaveTextContent('Yours')
})

test('rooms that fit keep the page-scrolling calendar, unchanged', async () => {
  calendarWidth(1200) // 56 + 6 × 168 = 1064 fits
  const api = createFakeApi()
  withRooms(api, 6)
  renderApp('/')
  await loaded()

  const section = calendar()
  expect(section.querySelector('[data-calendar-scroll]')).toBeNull()
  expect(section).not.toHaveAttribute('aria-describedby')
  expect(within(section).queryByText(/Scroll sideways/)).not.toBeInTheDocument()
  const head = section.querySelector<HTMLElement>('.sticky.z-20')!
  expect(head.style.gridTemplateColumns).toBe('56px repeat(6, minmax(0, 1fr))')
  expect(head.style.minWidth).toBe('')
  expect(head).toHaveClass('top-[var(--head-top,112px)]')
})

test('the Week view never scrolls sideways, however narrow', async () => {
  calendarWidth(400)
  const api = createFakeApi()
  withRooms(api, 8)
  renderApp('/?view=week')
  const week = await screen.findByRole('region', { name: /week of/ })

  expect(week.querySelector('[data-calendar-scroll]')).toBeNull()
  expect(within(week).getAllByRole('group')).toHaveLength(7)
  expect(week.querySelector<HTMLElement>('.sticky.z-20')!.style.gridTemplateColumns).toBe('56px repeat(7, minmax(0, 1fr))')
})

test('in the scroll area the arrow keys still move across all eight rooms', async () => {
  calendarWidth(720)
  const api = createFakeApi()
  withRooms(api, 8)
  renderApp('/')
  await loaded()

  const section = calendar()
  const rooms = within(section).getAllByRole('group').map((group) => group.getAttribute('aria-label'))
  const first = section.querySelector<HTMLElement>('[data-slot][tabindex="0"]')!
  first.focus()
  for (let step = 0; step < 7; step++) fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' })
  expect(document.activeElement).toHaveAttribute('aria-label', expect.stringMatching(new RegExp(`^Book ${rooms[7]} from`)))
})
