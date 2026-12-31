/**
 * What an Office Administrator is told after acting (U7), and that an admin dialog cannot
 * be lost while its change is being saved (U11).
 *
 * jsdom has no screen reader: that the live region exists before a message arrives, and
 * that each notice is a new element inside it, is what is checked here; how a particular
 * screen reader speaks it is not.
 */
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect, test } from 'vitest'
import type { CalendarSyncStatus } from '../api/types'
import { officeCancellationNote, officeCancellationTone } from '../lib/calendarSync'
import { at, createFakeApi, HUDDLE_ROOM, NOURA, TODAY, type FakeApi } from './fakeApi'
import { renderApp } from './renderApp'

function asAdmin(calendarSync: CalendarSyncStatus = 'disabled'): FakeApi {
  const api = createFakeApi()
  api.state.employee = NOURA
  api.state.calendarSync = calendarSync
  api.state.rooms.push({ ...HUDDLE_ROOM })
  api.addBooking({ title: 'Layla planning', start_at: at(TODAY, '13:00'), end_at: at(TODAY, '14:00') })
  return api
}

/** The page's one live region for confirmations (the Toast). */
function liveRegion(): HTMLElement {
  const region = document.querySelector<HTMLElement>('[aria-live="polite"][aria-atomic="true"]')
  expect(region).not.toBeNull()
  return region!
}

/** The notice now shown in the live region, once there is one. */
async function notice(): Promise<HTMLElement> {
  return waitFor(() => within(liveRegion()).getByRole('status'))
}

async function cancelOnBehalf(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: 'Cancel Layla planning' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Cancel on the employee’s behalf' }))
  await user.type(dialog.getByRole('textbox', { name: 'Reason' }), 'Fire drill')
  await user.click(dialog.getByRole('button', { name: 'Cancel booking' }))
}

// --- U7: the calendar outcome of a cancellation ------------------------------------------

const CANCELLED = 'Cancelled “Layla planning” for Layla Test.'

test.each([
  { state: 'synced', tone: 'success', note: 'Its Google Calendar event was removed.' },
  {
    state: 'pending',
    tone: 'pending',
    note: 'Its Google Calendar event has not been removed yet. Atrium keeps trying by itself.',
  },
  {
    state: 'failed',
    tone: 'warning',
    note: 'Its Google Calendar event could not be removed, so it is still there. Layla Test can try again from the booking.',
  },
  { state: 'disabled', tone: 'success', note: null },
] as const)('cancelling on behalf with the calendar $state reports the booking and its event separately', async ({ state, tone, note }) => {
  const api = asAdmin(state)
  const { user } = renderApp('/admin')

  await cancelOnBehalf(user)

  const shown = await notice()
  expect(within(shown).getByText(note ? `${CANCELLED} ${note}` : CANCELLED)).toBeInTheDocument()
  expect(shown).toHaveAttribute('data-tone', tone)
  expect(api.state.bookings[0].status).toBe('cancelled') // cancelled in every case
  // Only a confirmed removal is called one; without sync nothing is said about a calendar.
  if (state !== 'synced') expect(shown).not.toHaveTextContent('was removed')
  if (state === 'disabled') expect(shown).not.toHaveTextContent('Google Calendar')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('each calendar outcome has its own tone, and an unknown one claims nothing', () => {
  const tones = (['synced', 'pending', 'failed'] as const).map(officeCancellationTone)
  expect(tones).toEqual(['success', 'pending', 'warning'])
  expect(officeCancellationTone('disabled')).toBe('success')
  for (const unknown of ['disabled', null, undefined] as const) {
    expect(officeCancellationNote(unknown, 'Layla Test')).toBeNull()
  }
  // The administrator cannot retry from here, so the note never tells them to.
  for (const state of ['synced', 'pending', 'failed'] as const) {
    expect(officeCancellationNote(state, 'Layla Test')).not.toMatch(/Open the booking/)
  }
})

test('a calendar event that could not be removed stays on screen until dismissed', async () => {
  asAdmin('failed')
  const { user } = renderApp('/admin')
  await cancelOnBehalf(user)
  const shown = await notice()

  await new Promise((resolve) => setTimeout(resolve, 150))
  expect(shown).toBeInTheDocument()
  await user.click(within(shown).getByRole('button', { name: 'Dismiss' }))
  expect(within(liveRegion()).queryByRole('status')).not.toBeInTheDocument()
})

// --- U7: the confirmation is announced ---------------------------------------------------

test('the live region is in the page before any message, and messages are placed inside it', async () => {
  asAdmin()
  const { user } = renderApp('/admin')
  await screen.findByRole('button', { name: 'Cancel Layla planning' })
  const region = liveRegion()
  expect(region).toBeEmptyDOMElement() // present, saying nothing yet

  await cancelOnBehalf(user)

  expect(await notice()).toHaveTextContent(CANCELLED)
  expect(liveRegion()).toBe(region) // the same region, not one mounted with the message
  await user.click(within(region).getByRole('button', { name: 'Dismiss' }))
  expect(region).toBeEmptyDOMElement()
  expect(liveRegion()).toBe(region) // and it stays for the next message
})

test('the same confirmation twice in a row is shown as a new notice each time, never two at once', async () => {
  asAdmin()
  const { user } = renderApp('/admin?view=rooms')
  const save = async () => {
    await user.click(await screen.findByRole('button', { name: 'Edit Huddle Room' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Edit Huddle Room' }))
    await user.click(dialog.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  }

  await save()
  const first = await notice()
  expect(first).toHaveTextContent('Room “Huddle Room” saved.')

  await save()
  await waitFor(() => expect(first).not.toBeInTheDocument()) // replaced, so it is announced again
  const second = await notice()
  expect(second).toHaveTextContent('Room “Huddle Room” saved.')
  expect(within(liveRegion()).getAllByRole('status')).toHaveLength(1)
})

test('a new confirmation replaces the previous one: nothing stale is left', async () => {
  asAdmin('failed')
  const { user } = renderApp('/admin')
  await cancelOnBehalf(user)
  expect(await notice()).toHaveAttribute('data-tone', 'warning')

  await user.click(screen.getByRole('tab', { name: 'Rooms' }))
  await user.click(await screen.findByRole('button', { name: 'Deactivate Huddle Room' }))
  await user.click(await screen.findByRole('button', { name: 'Deactivate room' }))

  await waitFor(() => expect(liveRegion()).toHaveTextContent('Room “Huddle Room” deactivated.'))
  expect(liveRegion()).not.toHaveTextContent('Cancelled')
  expect(within(liveRegion()).getByRole('status')).toHaveAttribute('data-tone', 'success')
})

// --- U11: dialogs stay open while saving -------------------------------------------------

interface SavingDialog {
  label: string
  route: string
  /** The request that saves, as the fake API names it. */
  request: (api: FakeApi) => [method: string, path: string]
  /** Opens the dialog and fills it in, ready to submit. */
  open: (user: UserEvent) => Promise<HTMLElement>
  submit: string
  saving: string
  cancel: string
  done: string
}

const DIALOGS: SavingDialog[] = [
  {
    label: 'cancelling on behalf',
    route: '/admin',
    request: (api) => ['POST', `/admin/bookings/${api.state.bookings[0].id}/cancel`],
    open: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'Cancel Layla planning' }))
      const dialog = await screen.findByRole('dialog')
      await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Fire drill')
      return dialog
    },
    submit: 'Cancel booking',
    saving: 'Cancelling…',
    cancel: 'Keep booking',
    done: CANCELLED,
  },
  {
    label: 'creating a room',
    route: '/admin?view=rooms',
    request: () => ['POST', '/admin/rooms'],
    open: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'New room' }))
      const dialog = await screen.findByRole('dialog')
      await user.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'Quiet Corner')
      await user.type(within(dialog).getByRole('textbox', { name: /Capacity/ }), '2')
      return dialog
    },
    submit: 'Create room',
    saving: 'Saving…',
    cancel: 'Cancel',
    done: 'Room “Quiet Corner” created.',
  },
  {
    label: 'editing a room',
    route: '/admin?view=rooms',
    request: () => ['PATCH', `/admin/rooms/${HUDDLE_ROOM.id}`],
    open: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'Edit Huddle Room' }))
      return screen.findByRole('dialog')
    },
    submit: 'Save changes',
    saving: 'Saving…',
    cancel: 'Cancel',
    done: 'Room “Huddle Room” saved.',
  },
  {
    label: 'deactivating a room',
    route: '/admin?view=rooms',
    request: () => ['POST', `/admin/rooms/${HUDDLE_ROOM.id}/deactivate`],
    open: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'Deactivate Huddle Room' }))
      return screen.findByRole('dialog')
    },
    submit: 'Deactivate room',
    saving: 'Saving…',
    cancel: 'Cancel',
    done: 'Room “Huddle Room” deactivated.',
  },
]

test.each(DIALOGS)('while $label is being saved, no way of closing closes the dialog; then it is confirmed once', async (item) => {
  const api = asAdmin()
  const { user } = renderApp(item.route)
  const dialog = await item.open(user)
  const [method, path] = item.request(api)
  const release = api.hold(method, path)

  await user.click(within(dialog).getByRole('button', { name: item.submit }))

  // It says it is working, and every control that would close or resend is off.
  expect(await within(dialog).findByRole('button', { name: item.saving })).toBeDisabled()
  expect(within(dialog).getByRole('button', { name: item.cancel })).toBeDisabled()
  expect(within(dialog).getByRole('button', { name: 'Close dialog' })).toBeDisabled()

  await user.click(within(dialog).getByRole('button', { name: item.cancel })) // the dialog's own button
  await user.click(within(dialog).getByRole('button', { name: 'Close dialog' })) // the corner button
  fireEvent(dialog, new Event('cancel', { cancelable: true })) // Escape
  await user.click(dialog) // the backdrop
  fireEvent.submit(dialog.querySelector('form')!) // Enter again
  expect(dialog).toBeInTheDocument()
  expect(dialog).toHaveAttribute('open')

  release()
  expect(await notice()).toHaveTextContent(item.done)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(api.callsTo(method, path)).toHaveLength(1)
})

test.each(DIALOGS)('$label: two submits in the same instant send one request', async (item) => {
  const api = asAdmin()
  const { user } = renderApp(item.route)
  const dialog = await item.open(user)
  const [method, path] = item.request(api)
  const release = api.hold(method, path)

  // Both are handled before React renders again (no "Saving…" in between).
  const form = dialog.querySelector('form')!
  act(() => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  })
  await waitFor(() => expect(api.callsTo(method, path).length).toBeGreaterThan(0))
  release()

  expect(await notice()).toHaveTextContent(item.done)
  expect(api.callsTo(method, path)).toHaveLength(1)
})

test.each(DIALOGS)('$label: after a failed save the error is shown and the dialog works again', async (item) => {
  const api = asAdmin()
  const { user } = renderApp(item.route)
  const dialog = await item.open(user)
  const [method, path] = item.request(api)
  api.fail(method, path, { status: 500 })

  await user.click(within(dialog).getByRole('button', { name: item.submit }))

  expect(await within(dialog).findByRole('alert')).toHaveTextContent('Something went wrong on the server.')
  expect(within(dialog).getByRole('button', { name: item.submit })).toBeEnabled()
  expect(within(dialog).getByRole('button', { name: item.cancel })).toBeEnabled()
  expect(within(dialog).getByRole('button', { name: 'Close dialog' })).toBeEnabled()

  // Trying again works (the failure was planned once), and is confirmed.
  await user.click(within(dialog).getByRole('button', { name: item.submit }))
  expect(await notice()).toHaveTextContent(item.done)
  expect(api.callsTo(method, path)).toHaveLength(2)
})

const DISMISSALS: [string, (user: UserEvent, dialog: HTMLElement, item: SavingDialog) => Promise<unknown>][] = [
  ['its own button', (user, dialog, item) => user.click(within(dialog).getByRole('button', { name: item.cancel }))],
  ['the corner close button', (user, dialog) => user.click(within(dialog).getByRole('button', { name: 'Close dialog' }))],
  ['Escape', async (_user, dialog) => fireEvent(dialog, new Event('cancel', { cancelable: true }))],
  ['a click outside the form', (user, dialog) => user.click(dialog)],
]

test.each(DISMISSALS)('after a failed save an admin dialog can be closed again by %s, and nothing is saved', async (_, dismiss) => {
  for (const item of DIALOGS) {
    const api = asAdmin()
    const view = renderApp(item.route)
    const dialog = await item.open(view.user)
    const [method, path] = item.request(api)
    api.fail(method, path, { status: 500 })
    await view.user.click(within(dialog).getByRole('button', { name: item.submit }))
    await within(dialog).findByRole('alert')

    await dismiss(view.user, dialog, item)

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(within(liveRegion()).queryByRole('status')).not.toBeInTheDocument()
    expect(api.callsTo(method, path)).toHaveLength(1)
    view.unmount()
  }
})

test('before anything is saved, an admin dialog closes as it always did', async () => {
  for (const item of DIALOGS) {
    for (const [, dismiss] of DISMISSALS) {
      const api = asAdmin()
      const view = renderApp(item.route)
      const dialog = await item.open(view.user)

      await dismiss(view.user, dialog, item)

      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(api.callsTo(...item.request(api))).toHaveLength(0)
      view.unmount()
    }
  }
}, 30_000)
