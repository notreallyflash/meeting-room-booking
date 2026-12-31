/**
 * An in-memory stand-in for the backend, installed in place of `fetch`.
 * It follows the real API contract (paths, status codes, response shapes,
 * +03:00 timestamps) closely enough that the app cannot tell the difference.
 */

import { vi } from 'vitest'
import type {
  AdminBooking,
  AdminRoom,
  AuditEntry,
  Availability,
  Booking,
  CalendarSyncStatus,
  Employee,
  Interval,
  ItemKind,
  ItemState,
  MeetingItem,
  Room,
  RoomUtilisation,
  ScheduledBooking,
} from '../api/types'

export const LAYLA: Employee = {
  id: '11111111-1111-4111-8111-111111111111',
  full_name: 'Layla Test',
  email: 'layla@example.com',
  role: 'employee',
}
export const OMAR: Employee = {
  id: '22222222-2222-4222-8222-222222222222',
  full_name: 'Omar Test',
  email: 'omar@example.com',
  role: 'employee',
}
/** An Office Administrator. Start signed in with `api.state.employee = NOURA`. */
export const NOURA: Employee = {
  id: '55555555-5555-4555-8555-555555555555',
  full_name: 'Noura Admin',
  email: 'noura@example.com',
  role: 'admin',
}
/** Both fake employees use this password. */
export const PASSWORD = 'correct-horse-battery'

/** The registration endpoints' fixed answers, as the backend words them. */
export const REGISTER_REQUESTED =
  'If this email address can be registered, we have sent a link to it to finish creating the account. Check your inbox; the link expires soon.'
export const LINK_INVALID =
  'This link has expired, was already used or is not valid. Start again to get a new link.'
export const LINK_EXPIRED = 'This link has expired. Request a new link to finish creating your account.'

/** The migration-seeded room every V1 booking belongs to: its real id, capacity unknown. */
export const HQ_ROOM: Room = {
  id: '00000000-0000-4000-8000-000000000001',
  name: 'Classroom',
  capacity: null,
  description: null,
  amenities: [],
  is_active: true,
}
/** Extra rooms a test can add with `api.state.rooms.push(...)`. Only HQ exists by default. */
export const MEETING_ROOM: Room = {
  id: 'b0a2d000-0000-4000-8000-000000000010',
  name: 'Meeting Room',
  capacity: 10,
  description: 'Large meeting table for leadership reviews and client meetings.',
  amenities: ['display', 'speakerphone', 'video_conferencing', 'wheelchair_access'],
  is_active: true,
}
export const HUDDLE_ROOM: Room = {
  id: 'b0a2d000-0000-4000-8000-000000000020',
  name: 'Huddle Room',
  capacity: 4,
  description: 'Small room for quick stand-ups and one-to-one conversations.',
  amenities: ['display', 'whiteboard'],
  is_active: true,
}

/** Tests run at 09:00 Kuwait time on Sunday 6 December 2026. */
interface FakeItem extends Omit<MeetingItem, 'assignee'> {
  assignee_id: string | null
}

interface FakeWorkspace {
  notes: string
  version: number
  saved_at: string | null
  items: FakeItem[]
}

export const NOW = '2026-12-06T09:00:00+03:00'
export const TODAY = '2026-12-06'

interface StoredBooking extends Booking {
  booked_by: string
  /** The employee who made the booking. */
  owner: string
  /** Set when an Office Administrator cancelled it: who. */
  cancelled_by_name?: string | null
}

interface Call {
  method: string
  path: string
  /** The query string, e.g. '?date=2026-12-06&room_id=...', or ''. */
  query: string
  body: unknown
  credentials: RequestCredentials | undefined
}

/** 'network': no server reached. 'timeout': no answer within the client's time limit. */
type Failure = { status: number; detail?: string; headers?: Record<string, string> } | 'network' | 'timeout'

/** Kuwait wall-clock time on a day, as the API writes it. */
export function at(day: string, time: string): string {
  return `${day}T${time}:00+03:00`
}

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

function nextDay(day: string): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + 1)
  return date.toISOString().slice(0, 10)
}

function inKuwait(epochMs: number): string {
  return new Date(epochMs + 3 * 3_600_000).toISOString().replace('.000Z', '+03:00')
}

export function createFakeApi(options: { loggedIn?: boolean } = {}) {
  let sequence = 0
  const state = {
    loggedIn: options.loggedIn ?? true,
    /** Who the session cookie belongs to. */
    employee: LAYLA as Employee,
    bookings: [] as StoredBooking[],
    /** Every room, active or not. GET /rooms lists the active ones, by name. */
    rooms: [{ ...HQ_ROOM }] as Room[],
    /** Office hours as HH:MM, or null for a whole-day window. */
    hours: { open: '08:00', close: '18:00' } as { open: string; close: string } | null,
    nonWorkingDays: [] as string[],
    /** REGISTRATION_ENABLED on the server (off by default, as there). */
    registrationEnabled: false,
    /**
     * What Google Calendar sync answers for the next create, cancel or retry, as the
     * server would ('disabled' is sync switched off, the server's default).
     */
    calendarSync: 'disabled' as CalendarSyncStatus,
    /** Every POST /auth/register body received. */
    registrationRequests: [] as { full_name: string; email: string }[],
    /** Accounts created through registration, with their passwords. */
    registered: [] as { employee: Employee; password: string }[],
    /** The admin audit trail, newest first, as the fake records it. */
    audit: [] as AuditEntry[],
    /** What GET /admin/utilisation answers (the arithmetic is tested on the server). */
    utilisation: [] as RoomUtilisation[],
    /** How many /admin requests reached the fake as an administrator. */
    adminRequests: 0,
    /** Meeting workspaces by booking id. One exists only once something was written. */
    workspaces: {} as Record<string, FakeWorkspace>,
    /** Employees besides Layla, Omar and Noura that the name search can find. */
    colleagues: [] as { id: string; name: string }[],
    /** Ids of employees who can no longer sign in. */
    inactive: [] as string[],
    /** Name searches the signed-in employee may still run in this window. */
    searchesLeft: 40,
  }

  function hasContent(bookingId: string): boolean {
    const workspace = state.workspaces[bookingId]
    return !!workspace && (workspace.notes !== '' || workspace.items.length > 0)
  }

  function workspaceOf(bookingId: string): FakeWorkspace {
    state.workspaces[bookingId] ??= { notes: '', version: 0, saved_at: null, items: [] }
    return state.workspaces[bookingId]
  }

  function people(): { id: string; name: string }[] {
    return [LAYLA, OMAR, NOURA].map((e) => ({ id: e.id, name: e.full_name })).concat(state.colleagues)
  }

  function itemOut(item: FakeItem): MeetingItem {
    const person = people().find((p) => p.id === item.assignee_id)
    return {
      id: item.id,
      kind: item.kind,
      text: item.text,
      state: item.state,
      created_at: item.created_at,
      done_at: item.done_at,
      due_on: item.due_on,
      assignee: person ? { ...person, active: !state.inactive.includes(person.id) } : null,
    }
  }

  /** Put an item straight into a booking's workspace, as if written earlier. */
  function addItem(
    bookingId: string,
    kind: ItemKind,
    text: string,
    extra: Partial<Pick<FakeItem, 'state' | 'due_on' | 'assignee_id'>> = {},
  ): FakeItem {
    sequence += 1
    const item: FakeItem = {
      id: `10000000-0000-4000-8000-${String(sequence).padStart(12, '0')}`,
      kind,
      text,
      state: extra.state ?? 'open',
      created_at: NOW,
      done_at: extra.state === 'done' ? NOW : null,
      due_on: extra.due_on ?? null,
      assignee_id: extra.assignee_id ?? null,
    }
    workspaceOf(bookingId).items.push(item)
    return item
  }

  function meetingRoute(method: string, path: string, query: URLSearchParams, body: unknown): Response | null {
    const roomName = (b: StoredBooking) => state.rooms.find((r) => r.id === b.room_id)?.name ?? '?'
    const everyAction = () =>
      Object.entries(state.workspaces).flatMap(([bookingId, workspace]) =>
        workspace.items
          .filter((item) => item.kind === 'action')
          .map((item) => ({ item, booking: state.bookings.find((b) => b.id === bookingId)! })),
      )
    const assignedOut = ({ item, booking }: { item: FakeItem; booking: StoredBooking }) => ({
      id: item.id,
      text: item.text,
      state: item.state,
      due_on: item.due_on,
      done_at: item.done_at,
      meeting: {
        title: booking.title,
        date: booking.start_at.slice(0, 10),
        room_name: roomName(booking),
        booked_by: employeeById(booking.owner).full_name,
      },
      booking_id: isMine(booking) ? booking.id : null,
    })

    if (method === 'GET' && path === '/employees/search') {
      const q = (query.get('q') ?? '').trim().replace(/\s+/g, ' ').toLowerCase()
      if ((q.match(/[\p{L}\p{N}]/gu) ?? []).length < 2) {
        return json(422, { detail: 'Type at least two letters of a name.' })
      }
      state.searchesLeft -= 1
      if (state.searchesLeft < 0) {
        return json(429, { detail: 'Too many searches. Try again in a few minutes.' }, { 'Retry-After': '600' })
      }
      const found = people()
        .filter((p) => !state.inactive.includes(p.id))
        .filter((p) => (' ' + p.name.toLowerCase()).replace(/-/g, ' ').includes(' ' + q) || p.name.toLowerCase().startsWith(q))
        .sort((a, b) => a.name.localeCompare(b.name))
      return json(200, found.slice(0, 8))
    }
    if (method === 'GET' && path === '/action-items/assigned-to-me') {
      return json(200, everyAction().filter(({ item }) => item.assignee_id === state.employee.id).map(assignedOut))
    }
    if (method === 'GET' && path === '/action-items/assigned-by-me') {
      const mine = everyAction().filter(
        ({ item, booking }) => isMine(booking) && item.assignee_id && item.assignee_id !== state.employee.id,
      )
      return json(
        200,
        mine.map(({ item, booking }) => ({
          id: item.id,
          text: item.text,
          state: item.state,
          due_on: item.due_on,
          done_at: item.done_at,
          assignee: itemOut(item).assignee,
          booking_id: booking.id,
          meeting_title: booking.title,
          meeting_date: booking.start_at.slice(0, 10),
          room_name: roomName(booking),
        })),
      )
    }
    const status = path.match(/^\/action-items\/([0-9a-f-]+)\/status$/)
    if (status && method === 'PATCH') {
      const found = everyAction().find(({ item }) => item.id === status[1] && item.assignee_id === state.employee.id)
      if (!found) return json(404, { detail: 'Action item not found' })
      if (found.item.state === 'dropped') {
        return json(409, { detail: 'This action item was closed by the person who set it.' })
      }
      found.item.state = (body as { state: ItemState }).state
      found.item.done_at = found.item.state === 'done' ? NOW : null
      return json(200, assignedOut(found))
    }

    const match = path.match(/^\/bookings\/([0-9a-f-]+)\/workspace(\/.*)?$/)
    if (!match) return null
    const booking = state.bookings.find((b) => b.id === match[1] && isMine(b))
    // The same answer for someone else's booking as for one that does not exist.
    if (!booking) return json(404, { detail: 'Booking not found' })
    const rest = match[2] ?? ''
    const editable = booking.status === 'confirmed'
    const cancelled = () =>
      json(409, { detail: 'This booking was cancelled. Its meeting workspace can no longer be changed.' })
    const assignable = (id: unknown) => people().some((p) => p.id === id) && !state.inactive.includes(String(id))

    if (method === 'GET' && rest === '') {
      const workspace = state.workspaces[booking.id] // reading creates nothing
      const items = (workspace?.items ?? []).map(itemOut)
      return json(200, {
        booking: {
          id: booking.id,
          title: booking.title,
          start_at: booking.start_at,
          end_at: booking.end_at,
          status: booking.status,
          room_name: roomName(booking),
        },
        editable,
        notes: workspace?.notes ?? '',
        notes_version: workspace?.version ?? 0,
        notes_saved_at: workspace?.saved_at ?? null,
        agenda: items.filter((i) => i.kind === 'agenda'),
        decisions: items.filter((i) => i.kind === 'decision'),
        actions: items.filter((i) => i.kind === 'action'),
      })
    }
    if (method === 'PUT' && rest === '/notes') {
      if (!editable) return cancelled()
      const { notes, base_version } = body as { notes: string; base_version: number }
      const current = state.workspaces[booking.id]
      const version = current?.version ?? 0
      if (version !== base_version) {
        if (version === base_version + 1 && current?.notes === notes) {
          return json(200, { notes_version: version, notes_saved_at: current.saved_at })
        }
        return json(409, { detail: 'These notes were changed somewhere else since you opened them.' })
      }
      const workspace = workspaceOf(booking.id)
      Object.assign(workspace, { notes, version: version + 1, saved_at: inKuwait(Date.now()) })
      return json(200, { notes_version: workspace.version, notes_saved_at: workspace.saved_at })
    }
    if (method === 'POST' && rest === '/items') {
      if (!editable) return cancelled()
      const sent = body as { id: string; kind: ItemKind; text: string; assignee_id?: string | null; due_on?: string | null }
      const existing = state.workspaces[booking.id]?.items.find((i) => i.id === sent.id)
      if (existing) return json(200, itemOut(existing))
      if (sent.assignee_id && !assignable(sent.assignee_id)) return json(422, { detail: 'Choose an active employee.' })
      const item: FakeItem = {
        id: sent.id,
        kind: sent.kind,
        text: sent.text.trim(),
        state: 'open',
        created_at: inKuwait(Date.now()),
        done_at: null,
        due_on: sent.due_on ?? null,
        assignee_id: sent.assignee_id ?? null,
      }
      workspaceOf(booking.id).items.push(item)
      return json(201, itemOut(item))
    }
    if (method === 'PUT' && rest === '/agenda-order') {
      if (!editable) return cancelled()
      const { ids } = body as { ids: string[] }
      const workspace = workspaceOf(booking.id)
      const agenda = workspace.items.filter((i) => i.kind === 'agenda')
      if (ids.length !== agenda.length || agenda.some((i) => !ids.includes(i.id))) {
        return json(409, { detail: 'The agenda has changed. Reload it and try again.' })
      }
      workspace.items = [
        ...ids.map((id) => agenda.find((i) => i.id === id)!),
        ...workspace.items.filter((i) => i.kind !== 'agenda'),
      ]
      return new Response(null, { status: 204 })
    }
    const itemMatch = rest.match(/^\/items\/([0-9a-f-]+)$/)
    if (itemMatch) {
      const workspace = state.workspaces[booking.id]
      const item = workspace?.items.find((i) => i.id === itemMatch[1])
      if (method === 'DELETE') {
        if (!editable) return cancelled()
        if (workspace) workspace.items = workspace.items.filter((i) => i.id !== itemMatch[1])
        return new Response(null, { status: 204 })
      }
      if (method === 'PATCH') {
        if (!item) return json(404, { detail: 'Item not found' })
        const change = body as Partial<Pick<FakeItem, 'text' | 'state' | 'due_on' | 'assignee_id'>>
        const followUp = item.kind === 'action' && Object.keys(change).every((k) => k === 'state' || k === 'assignee_id')
        if (!editable && !followUp) return cancelled()
        if (change.assignee_id && change.assignee_id !== item.assignee_id && !assignable(change.assignee_id)) {
          return json(422, { detail: 'Choose an active employee.' })
        }
        Object.assign(item, change)
        item.done_at = item.state === 'done' ? (item.done_at ?? NOW) : null
        return json(200, itemOut(item))
      }
    }
    return null
  }
  /** Tokens of links that were "emailed" and not used yet. */
  const links = new Map<string, { full_name: string; email: string; expired?: boolean }>()
  const calls: Call[] = []
  const failures = new Map<string, { failure: Failure; once: boolean }>()
  const gates = new Map<string, Promise<void>>()

  function addBooking(
    fields: Pick<Booking, 'title' | 'start_at' | 'end_at'> &
      Partial<
        Pick<StoredBooking, 'description' | 'status' | 'booked_by' | 'room_id' | 'attendee_count' | 'calendar_sync'>
      > & {
        mine?: boolean
      },
  ): StoredBooking {
    sequence += 1
    // `mine: false` means a booking by Omar; the default is one by Layla.
    const owner = (fields.mine ?? true) ? LAYLA : OMAR
    const booking: StoredBooking = {
      id: `00000000-0000-4000-8000-${String(sequence).padStart(12, '0')}`,
      title: fields.title,
      description: fields.description ?? null,
      start_at: fields.start_at,
      end_at: fields.end_at,
      status: fields.status ?? 'confirmed',
      created_at: NOW,
      updated_at: NOW,
      // As on the server: without a room, the HQ room.
      room_id: fields.room_id ?? HQ_ROOM.id,
      attendee_count: fields.attendee_count ?? null,
      calendar_sync: fields.calendar_sync ?? state.calendarSync,
      owner: owner.id,
      booked_by: fields.booked_by ?? owner.full_name,
    }
    state.bookings.push(booking)
    return booking
  }

  /** Whether a booking belongs to whoever is signed in right now. */
  function isMine(booking: StoredBooking): boolean {
    return booking.owner === state.employee.id
  }

  function publicBooking(booking: StoredBooking): Booking {
    return {
      id: booking.id,
      title: booking.title,
      description: booking.description,
      start_at: booking.start_at,
      end_at: booking.end_at,
      status: booking.status,
      created_at: booking.created_at,
      updated_at: booking.updated_at,
      room_id: booking.room_id,
      attendee_count: booking.attendee_count,
      calendar_sync: booking.calendar_sync,
      // As the server: always present on an own booking.
      cancelled_by_office: booking.cancel_reason != null,
      cancel_reason: booking.cancel_reason ?? null,
      has_workspace: hasContent(booking.id),
    }
  }

  // --- Office Administrator endpoints (backend/app/api/admin.py) ---------------------------

  function employeeById(id: string): Employee {
    const known = [LAYLA, OMAR, NOURA, ...state.registered.map((r) => r.employee)]
    return known.find((e) => e.id === id) ?? LAYLA
  }

  function audit(action: string, targetType: AuditEntry['target_type'], targetId: string, reason: string | null, detail: Record<string, unknown> = {}) {
    sequence += 1
    state.audit.unshift({
      id: `aaaaaaaa-0000-4000-8000-${String(sequence).padStart(12, '0')}`,
      created_at: NOW,
      actor_name: state.employee.full_name,
      action,
      target_type: targetType,
      target_id: targetId,
      reason,
      detail,
    })
  }

  function adminRoom(room: Room): AdminRoom {
    const now = Date.now()
    const upcoming = state.bookings.filter(
      (b) => b.room_id === room.id && b.status === 'confirmed' && Date.parse(b.end_at) > now,
    ).length
    return { ...room, upcoming_bookings: upcoming }
  }

  function adminBooking(booking: StoredBooking): AdminBooking {
    const owner = employeeById(booking.owner)
    return {
      id: booking.id,
      title: booking.title,
      start_at: booking.start_at,
      end_at: booking.end_at,
      status: booking.status,
      room_id: booking.room_id,
      room_name: state.rooms.find((r) => r.id === booking.room_id)?.name ?? '?',
      attendee_count: booking.attendee_count,
      employee_id: owner.id,
      employee_name: owner.full_name,
      employee_email: owner.email,
      created_at: booking.created_at,
      cancelled_by_name: booking.cancelled_by_name ?? null,
      cancel_reason: booking.cancel_reason ?? null,
      calendar_sync: booking.calendar_sync ?? null,
    }
  }

  function roomProblem(body: Partial<Room>, id: string | null): Response | null {
    if (body.name !== undefined) {
      const name = String(body.name).trim()
      if (!name) return json(422, { detail: [{ msg: 'String should have at least 1 character' }] })
      if (state.rooms.some((r) => r.id !== id && r.name.toLowerCase() === name.toLowerCase())) {
        return json(409, { detail: 'A room with that name already exists.' })
      }
    }
    if (body.capacity !== undefined && !(Number.isInteger(body.capacity) && body.capacity! >= 1 && body.capacity! <= 500)) {
      return json(422, { detail: [{ msg: 'Input should be between 1 and 500' }] })
    }
    return null
  }

  function adminRoute(method: string, path: string, query: URLSearchParams, body: unknown): Response | null {
    if (!path.startsWith('/admin/')) return null
    if (state.employee.role !== 'admin') return json(403, { detail: 'Office Administrators only' })
    state.adminRequests += 1
    if (method === 'GET' && path === '/admin/rooms') {
      const rooms = [...state.rooms].sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()))
      return json(200, rooms.map(adminRoom))
    }
    if (method === 'POST' && path === '/admin/rooms') {
      const input = body as Partial<Room>
      const problem = roomProblem(input, null)
      if (problem) return problem
      sequence += 1
      const room: Room = {
        id: `cccccccc-0000-4000-8000-${String(sequence).padStart(12, '0')}`,
        name: String(input.name).trim(),
        capacity: input.capacity ?? null,
        description: input.description ?? null,
        amenities: [...(input.amenities ?? [])].sort(),
        is_active: true,
      }
      state.rooms.push(room)
      audit('room.create', 'room', room.id, null, { name: room.name })
      return json(201, adminRoom(room))
    }
    const roomMatch = path.match(/^\/admin\/rooms\/([0-9a-f-]+)(\/(?:de)?activate)?$/)
    if (roomMatch) {
      const room = state.rooms.find((r) => r.id === roomMatch[1])
      if (!room) return json(404, { detail: 'Room not found.' })
      const reason = ((body as { reason?: string | null } | undefined)?.reason ?? null) || null
      if (method === 'PATCH' && !roomMatch[2]) {
        const input = body as Partial<Room>
        const problem = roomProblem(input, room.id)
        if (problem) return problem
        const changed: Record<string, unknown> = {}
        for (const key of ['name', 'capacity', 'description', 'amenities'] as const) {
          if (input[key] !== undefined && JSON.stringify(input[key]) !== JSON.stringify(room[key])) {
            changed[key] = { from: room[key], to: input[key] }
            Object.assign(room, { [key]: key === 'name' ? String(input[key]).trim() : input[key] })
          }
        }
        if (Object.keys(changed).length > 0) audit('room.update', 'room', room.id, null, changed)
        return json(200, adminRoom(room))
      }
      if (method === 'POST' && roomMatch[2]) {
        const active = roomMatch[2] === '/activate'
        if (!active && room.id === HQ_ROOM.id) {
          return json(409, { detail: 'The original room cannot be deactivated.' })
        }
        if (room.is_active !== active) {
          room.is_active = active
          audit(active ? 'room.activate' : 'room.deactivate', 'room', room.id, reason)
        }
        return json(200, adminRoom(room))
      }
    }
    if (method === 'GET' && path === '/admin/bookings') {
      const from = query.get('from')
      const to = query.get('to')
      const search = (query.get('search') ?? '').toLowerCase()
      const limit = Number(query.get('limit') ?? 50)
      const offset = Number(query.get('offset') ?? 0)
      const all = state.bookings
        .map(adminBooking)
        .filter((b) => !from || b.start_at.slice(0, 10) >= from)
        .filter((b) => !to || b.start_at.slice(0, 10) <= to)
        .filter((b) => !query.get('room_id') || b.room_id === query.get('room_id'))
        .filter((b) => !query.get('status') || b.status === query.get('status'))
        .filter((b) => !query.get('calendar_sync') || b.calendar_sync === query.get('calendar_sync'))
        .filter(
          (b) =>
            !search ||
            [b.title, b.employee_name, b.employee_email].some((text) => text.toLowerCase().includes(search)),
        )
        .sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at))
      return json(200, { total: all.length, bookings: all.slice(offset, offset + limit) })
    }
    const cancelMatch = path.match(/^\/admin\/bookings\/([0-9a-f-]+)\/cancel$/)
    if (method === 'POST' && cancelMatch) {
      const reason = String((body as { reason?: string }).reason ?? '').trim()
      if (reason.length < 3 || reason.length > 300) {
        return json(422, { detail: [{ msg: 'String should have at least 3 characters' }] })
      }
      const booking = state.bookings.find((b) => b.id === cancelMatch[1])
      if (!booking) return json(404, { detail: 'Booking not found.' })
      if (booking.status === 'cancelled') return json(409, { detail: 'This booking is already cancelled.' })
      if (Date.parse(booking.end_at) <= Date.now()) {
        return json(409, { detail: 'This booking has already ended and cannot be cancelled.' })
      }
      booking.status = 'cancelled'
      booking.cancel_reason = reason
      booking.cancelled_by_name = state.employee.full_name
      booking.calendar_sync = state.calendarSync
      audit('booking.cancel', 'booking', booking.id, reason)
      return json(200, { id: booking.id, status: 'cancelled', cancel_reason: reason, calendar_sync: state.calendarSync })
    }
    if (method === 'GET' && path === '/admin/utilisation') {
      return json(200, state.utilisation)
    }
    if (method === 'GET' && path === '/admin/audit') {
      return json(200, state.audit.slice(0, Number(query.get('limit') ?? 50)))
    }
    return json(404, { detail: 'Not Found' })
  }

  /** Overlaps are per room: the same time in two rooms is fine. */
  function overlaps(roomId: string, start: number, end: number): boolean {
    return state.bookings.some(
      (b) =>
        b.room_id === roomId &&
        b.status === 'confirmed' &&
        Date.parse(b.start_at) < end &&
        Date.parse(b.end_at) > start,
    )
  }

  function activeRoom(id: string): Room | undefined {
    return state.rooms.find((room) => room.id === id && room.is_active)
  }

  function availability(day: string, room: Room, roomName: string): Availability {
    const working = !state.nonWorkingDays.includes(day)
    const dayStart = Date.parse(at(day, '00:00'))
    const dayEnd = Date.parse(at(nextDay(day), '00:00'))
    const window = !working
      ? null
      : state.hours
        ? { start_at: at(day, state.hours.open), end_at: at(day, state.hours.close) }
        : { start_at: at(day, '00:00'), end_at: at(nextDay(day), '00:00') }

    const confirmed = state.bookings
      .filter(
        (b) =>
          b.room_id === room.id &&
          b.status === 'confirmed' &&
          Date.parse(b.start_at) < dayEnd &&
          Date.parse(b.end_at) > dayStart,
      )
      .sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at))

    const intervals: Interval[] = []
    if (window) {
      const windowStart = Date.parse(window.start_at)
      const windowEnd = Date.parse(window.end_at)
      let cursor = windowStart
      const push = (start: number, end: number, bookingId: string | null) =>
        intervals.push({
          start_at: inKuwait(start),
          end_at: inKuwait(end),
          status: bookingId ? 'booked' : 'free',
          booking_id: bookingId,
        })
      for (const booking of confirmed) {
        const start = Math.max(Date.parse(booking.start_at), windowStart)
        const end = Math.min(Date.parse(booking.end_at), windowEnd)
        if (start >= end) continue
        if (start > cursor) push(cursor, start, null)
        push(start, end, booking.id)
        cursor = end
      }
      if (cursor < windowEnd) push(cursor, windowEnd, null)
    }

    return {
      date: day,
      timezone: 'Asia/Kuwait',
      room_name: roomName,
      slot_minutes: 30,
      is_working_day: working,
      window,
      bookings: confirmed.map(
        (b): ScheduledBooking => ({
          id: b.id,
          title: b.title,
          start_at: b.start_at,
          end_at: b.end_at,
          booked_by: b.booked_by,
          is_mine: isMine(b),
        }),
      ),
      intervals,
    }
  }

  function route(method: string, path: string, query: URLSearchParams, body: unknown): Response {
    // Public. calendar_sync is "off" exactly when sync is not configured (api/health.py).
    if (method === 'GET' && path === '/health') {
      return json(200, { status: 'ok', database: 'ok', calendar_sync: state.calendarSync === 'disabled' ? 'off' : 'ok' })
    }
    if (method === 'GET' && path === '/auth/registration') {
      return json(200, { enabled: state.registrationEnabled })
    }
    if (method === 'POST' && path === '/auth/register') {
      if (!state.registrationEnabled) return json(404, { detail: 'Not Found' })
      state.registrationRequests.push(body as { full_name: string; email: string })
      return json(202, { detail: REGISTER_REQUESTED })
    }
    if (method === 'POST' && path === '/auth/register/complete') {
      if (!state.registrationEnabled) return json(404, { detail: 'Not Found' })
      const { token, password } = body as { token: string; password: string }
      if (password.length < 12) {
        return json(422, { detail: [{ msg: 'String should have at least 12 characters' }] })
      }
      const link = links.get(token)
      if (!link) return json(400, { detail: LINK_INVALID })
      if (link.expired) return json(410, { detail: LINK_EXPIRED })
      links.delete(token) // works once
      sequence += 1
      const employee: Employee = {
        id: `33333333-3333-4333-8333-${String(sequence).padStart(12, '0')}`,
        full_name: link.full_name,
        email: link.email,
        role: 'employee',
      }
      state.registered.push({ employee, password })
      return json(201, { detail: 'Your account is ready. You can now sign in.' })
    }
    if (method === 'POST' && path === '/auth/login') {
      const { email, password } = body as { email: string; password: string }
      const accounts = [
        ...[LAYLA, OMAR, NOURA].map((employee) => ({ employee, password: PASSWORD })),
        ...state.registered,
      ]
      const account = accounts.find((a) => a.employee.email === email.toLowerCase())
      if (!account || password !== account.password) {
        return json(401, { detail: 'Invalid email or password' })
      }
      const employee = account.employee
      state.loggedIn = true
      state.employee = employee
      return json(200, employee)
    }
    if (method === 'POST' && path === '/auth/logout') {
      state.loggedIn = false
      return new Response(null, { status: 204 })
    }
    if (!state.loggedIn) return json(401, { detail: 'Not authenticated' })

    if (method === 'GET' && path === '/auth/me') return json(200, state.employee)
    const admin = adminRoute(method, path, query, body)
    if (admin) return admin
    if (method === 'GET' && path === '/rooms') {
      const listed = state.rooms
        .filter((room) => room.is_active)
        .sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()))
      return json(200, listed)
    }
    if (method === 'GET' && path === '/availability') {
      const day = query.get('date') ?? ''
      const roomId = query.get('room_id')
      // Without room_id: the HQ room under the configured ROOM_NAME, as in V1.
      if (roomId === null) return json(200, availability(day, HQ_ROOM, 'Classroom'))
      const room = activeRoom(roomId)
      if (!room) return json(404, { detail: 'Room not found.' })
      return json(200, availability(day, room, room.name))
    }
    const meeting = meetingRoute(method, path, query, body)
    if (meeting) return meeting
    if (method === 'GET' && path === '/bookings/mine') {
      const now = Date.now()
      const own = state.bookings.filter(isMine)
      const upcoming = query.get('scope') !== 'past'
      const list = upcoming
        ? own
            .filter((b) => b.status === 'confirmed' && Date.parse(b.end_at) > now)
            .sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at))
        : own
            .filter((b) => b.status === 'cancelled' || Date.parse(b.end_at) <= now)
            .sort((a, b) => Date.parse(b.start_at) - Date.parse(a.start_at))
      return json(200, list.map(publicBooking))
    }
    if (method === 'POST' && path === '/bookings') {
      const request = body as {
        title: string
        description?: string | null
        start_at: string
        end_at: string
        room_id?: string | null
        attendee_count?: number | null
      }
      const start = Date.parse(request.start_at)
      const end = Date.parse(request.end_at)
      if (!(end > start)) return json(422, { detail: 'end_at must be after start_at.' })
      if (start < Date.now()) return json(422, { detail: 'Bookings cannot start in the past.' })
      // The server's order: the room, then its capacity, then overlaps in that room.
      const roomId = request.room_id ?? HQ_ROOM.id
      const room = state.rooms.find((r) => r.id === roomId)
      if (!room) return json(422, { detail: 'Room not found.' })
      if (!room.is_active) return json(409, { detail: 'This room is not available for booking.' })
      const count = request.attendee_count ?? null
      if (count !== null) {
        if (room.capacity === null) {
          return json(422, {
            detail:
              "This room's capacity is not set yet, so an attendee count cannot be checked. Leave it out.",
          })
        }
        if (count > room.capacity) {
          return json(422, { detail: `This room holds at most ${room.capacity} people.` })
        }
      }
      if (overlaps(roomId, start, end)) {
        return json(409, { detail: 'The room is already booked for some or all of that time.' })
      }
      const created = addBooking({
        title: request.title,
        description: request.description ?? null,
        start_at: inKuwait(start),
        end_at: inKuwait(end),
        room_id: roomId,
        attendee_count: count,
        mine: state.employee.id === LAYLA.id,
      })
      return json(201, publicBooking(created))
    }
    const match = path.match(/^\/bookings\/([0-9a-f-]+)$/)
    if (match) {
      const booking = state.bookings.find((b) => b.id === match[1] && isMine(b))
      if (!booking) return json(404, { detail: 'Booking not found' })
      if (method === 'GET') return json(200, publicBooking(booking))
      if (method === 'DELETE') {
        if (booking.status === 'confirmed') {
          if (Date.parse(booking.end_at) <= Date.now()) {
            return json(409, {
              detail: 'This booking has already ended and cannot be cancelled.',
            })
          }
          booking.status = 'cancelled'
        }
        booking.calendar_sync = state.calendarSync
        return json(200, publicBooking(booking))
      }
    }
    const retry = path.match(/^\/bookings\/([0-9a-f-]+)\/calendar-sync$/)
    if (retry && method === 'POST') {
      const booking = state.bookings.find((b) => b.id === retry[1] && isMine(b))
      if (!booking) return json(404, { detail: 'Booking not found' })
      booking.calendar_sync = state.calendarSync
      return json(200, publicBooking(booking))
    }
    return json(404, { detail: 'Not Found' })
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = url.pathname.replace(/^\/api\/v1/, '')
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, path, query: url.search, body, credentials: init?.credentials })

    const key = `${method} ${path}`
    await gates.get(key)

    const planned = failures.get(key)
    if (planned) {
      if (planned.once) failures.delete(key)
      if (planned.failure === 'network') throw new TypeError('Failed to fetch')
      if (planned.failure === 'timeout') throw new DOMException('The operation timed out.', 'TimeoutError')
      return json(planned.failure.status, { detail: planned.failure.detail ?? 'Error' }, planned.failure.headers)
    }
    return route(method, path, url.searchParams, body)
  })
  vi.stubGlobal('fetch', fetchMock)

  return {
    state,
    calls,
    addBooking,
    addItem,
    /** A booking's workspace, created if it has none yet (as the first write does). */
    workspace: workspaceOf,
    /** "Email" a registration link for an address and return its token. */
    /** A link as if emailed; `expired` makes it a genuine link whose time has passed. */
    issueLink(email: string, fullName: string, { expired = false } = {}): string {
      sequence += 1
      const token = `link-token-${sequence}`
      links.set(token, { email, full_name: fullName, expired })
      return token
    },
    /** Requests seen for one endpoint, e.g. callsTo('POST', '/bookings'). */
    callsTo: (method: string, path: string) =>
      calls.filter((call) => call.method === method && call.path === path),
    /** Make an endpoint fail, once by default. */
    fail(method: string, path: string, failure: Failure, mode: 'once' | 'always' = 'once') {
      failures.set(`${method} ${path}`, { failure, once: mode === 'once' })
    },
    recover(method: string, path: string) {
      failures.delete(`${method} ${path}`)
    },
    /** Hold responses for an endpoint until the returned function is called. */
    hold(method: string, path: string): () => void {
      let release: () => void = () => {}
      gates.set(`${method} ${path}`, new Promise<void>((resolve) => (release = resolve)))
      return () => {
        gates.delete(`${method} ${path}`)
        release()
      }
    },
    /** Ends the session on the server without telling the app, like an expiry. */
    expireSession() {
      state.loggedIn = false
    },
    /** Another tab in the same browser signs in as someone else: the cookie changes. */
    switchEmployeeElsewhere(employee: Employee) {
      state.loggedIn = true
      state.employee = employee
    },
  }
}

export type FakeApi = ReturnType<typeof createFakeApi>
