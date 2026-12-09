import { useId, useState, type FormEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import {
  useAdminBookings,
  useAdminRooms,
  useAuditTrail,
  useCancelOnBehalf,
  useSaveRoom,
  useSetRoomActive,
  useUtilisation,
} from '../api/admin'
import { errorMessage } from '../api/client'
import type { AdminBooking, AdminRoom, AuditEntry, BookingStatus, RoomInput } from '../api/types'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Dialog } from '../components/ui/Dialog'
import { SelectField, TextAreaField, TextField } from '../components/ui/Field'
import { Panel } from '../components/ui/Panel'
import { Toast } from '../components/ui/Toast'
import { AMENITY_LABELS, amenityLabel } from '../lib/rooms'
import { addDays, formatDayShort, formatTime, formatTimeRange, officeDay, today } from '../lib/time'
import { useNow } from '../lib/useNow'

/** backend/app/models.py: CANCEL_REASON_MIN_LENGTH / MAX_LENGTH. */
const REASON_MIN = 3
const REASON_MAX = 300
const PAGE_SIZE = 25

const VIEWS = [
  { view: 'bookings', label: 'All bookings' },
  { view: 'rooms', label: 'Rooms' },
  { view: 'utilisation', label: 'Utilisation' },
  { view: 'audit', label: 'Audit trail' },
] as const
type View = (typeof VIEWS)[number]['view']

/**
 * Office Administrator screens, separate from the employee pages: every booking,
 * room management, utilisation and the audit trail. Reached only through the Admin
 * tab, which only administrators see; the server refuses all of it to anyone else.
 */
export function AdminPage() {
  const [params, setParams] = useSearchParams()
  const requested = params.get('view')
  const view: View = VIEWS.some((item) => item.view === requested) ? (requested as View) : 'bookings'
  const [toast, setToast] = useState<string | null>(null)

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-semibold tracking-wide text-accent-strong uppercase">Office administration</p>
          <h1 className="text-2xl font-semibold">Admin</h1>
        </div>
      </header>

      <div role="tablist" aria-label="Admin sections" className="flex gap-1 overflow-x-auto border-b border-line">
        {VIEWS.map((item) => (
          <button
            key={item.view}
            type="button"
            role="tab"
            aria-selected={view === item.view}
            onClick={() => setParams(item.view === 'bookings' ? {} : { view: item.view })}
            className={`relative shrink-0 px-3 py-2.5 text-sm font-semibold ${
              view === item.view ? 'text-ink' : 'text-ink-secondary hover:text-ink'
            }`}
          >
            {item.label}
            {view === item.view && (
              <span aria-hidden="true" className="absolute inset-x-3 -bottom-px h-0.5 rounded-full bg-accent" />
            )}
          </button>
        ))}
      </div>

      <div role="tabpanel">
        {view === 'bookings' && <BookingsView onDone={setToast} />}
        {view === 'rooms' && <RoomsView onDone={setToast} />}
        {view === 'utilisation' && <UtilisationView />}
        {view === 'audit' && <AuditView />}
      </div>

      {toast && <Toast message={toast} onDismiss={() => setToast(null)} />}
    </div>
  )
}

// --- Shared ------------------------------------------------------------------------------

function Loading() {
  return (
    <p role="status" className="px-5 py-8 text-center text-sm text-muted">
      Loading…
    </p>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="px-5 py-8 text-center text-sm text-muted">{children}</p>
}

function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div className="p-4">
      <Alert
        tone="error"
        action={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        {errorMessage(error)}
      </Alert>
    </div>
  )
}

function when(startAt: string, endAt: string): string {
  return `${formatDayShort(officeDay(startAt))}, ${formatTimeRange(startAt, endAt)}`
}

/** A reason of REASON_MIN to REASON_MAX characters, as the server requires. */
function reasonError(reason: string, required: boolean): string | undefined {
  const length = reason.trim().length
  if (length === 0) return required ? 'Give a reason; the employee will see it.' : undefined
  if (length < REASON_MIN) return `At least ${REASON_MIN} characters.`
  if (length > REASON_MAX) return `At most ${REASON_MAX} characters.`
  return undefined
}

// --- All bookings ------------------------------------------------------------------------

function BookingsView({ onDone }: { onDone: (message: string) => void }) {
  const rooms = useAdminRooms()
  const [from, setFrom] = useState(today())
  const [to, setTo] = useState(addDays(today(), 30))
  const [roomId, setRoomId] = useState('')
  const [status, setStatus] = useState<BookingStatus | ''>('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [cancelling, setCancelling] = useState<AdminBooking | null>(null)
  const now = useNow()

  const bookings = useAdminBookings({
    from: from || undefined,
    to: to || undefined,
    room_id: roomId || undefined,
    status: status || undefined,
    search: search.trim() || undefined,
    limit: PAGE_SIZE,
    offset: page * PAGE_SIZE,
  })
  const filter = <T,>(set: (value: T) => void) => (value: T) => {
    set(value)
    setPage(0)
  }
  const total = bookings.data?.total ?? 0

  return (
    <Panel
      title="All bookings"
      icon="list"
      aside={bookings.data && <span className="text-sm text-ink-secondary">{total} found</span>}
      flush
    >
      <div className="grid gap-3 border-b border-line p-4 sm:grid-cols-2 lg:grid-cols-5">
        <TextField label="From" type="date" value={from} onChange={(e) => filter(setFrom)(e.target.value)} />
        <TextField label="To" type="date" value={to} onChange={(e) => filter(setTo)(e.target.value)} />
        <SelectField label="Room" value={roomId} onChange={(e) => filter(setRoomId)(e.target.value)}>
          <option value="">All rooms</option>
          {rooms.data?.map((room) => (
            <option key={room.id} value={room.id}>
              {room.name}
              {room.is_active ? '' : ' (inactive)'}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Status"
          value={status}
          onChange={(e) => filter(setStatus)(e.target.value as BookingStatus | '')}
        >
          <option value="">Any status</option>
          <option value="confirmed">Confirmed</option>
          <option value="cancelled">Cancelled</option>
        </SelectField>
        <TextField
          label="Search"
          type="search"
          placeholder="Title, name or email"
          maxLength={100}
          value={search}
          onChange={(e) => filter(setSearch)(e.target.value)}
        />
      </div>

      {bookings.isPending ? (
        <Loading />
      ) : bookings.isError ? (
        <LoadError error={bookings.error} onRetry={() => void bookings.refetch()} />
      ) : bookings.data.bookings.length === 0 ? (
        <Empty>No bookings match these filters.</Empty>
      ) : (
        <ul className="divide-y divide-line" aria-busy={bookings.isFetching}>
          {bookings.data.bookings.map((booking) => {
            const ended = Date.parse(booking.end_at) <= now
            const cancellable = booking.status === 'confirmed' && !ended
            return (
              <li key={booking.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3.5 sm:px-5">
                <div className="min-w-0 flex-1">
                  <p className="font-semibold break-words">{booking.title}</p>
                  <p className="text-sm text-ink-secondary">
                    {when(booking.start_at, booking.end_at)} · {booking.room_name}
                  </p>
                  <p className="text-sm text-ink-secondary">
                    {booking.employee_name} <span className="text-muted">({booking.employee_email})</span>
                  </p>
                  {booking.cancel_reason && (
                    <p className="mt-1 text-sm">
                      Cancelled by {booking.cancelled_by_name ?? 'the office'}: “{booking.cancel_reason}”
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                      booking.status === 'cancelled'
                        ? 'bg-danger-soft text-danger'
                        : ended
                          ? 'bg-canvas-deep text-ink-secondary'
                          : 'bg-success-soft text-success'
                    }`}
                  >
                    {booking.status === 'cancelled' ? 'Cancelled' : ended ? 'Ended' : 'Confirmed'}
                  </span>
                  {cancellable && (
                    <Button size="sm" variant="danger-outline" onClick={() => setCancelling(booking)}>
                      Cancel<span className="sr-only"> {booking.title}</span>
                    </Button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {total > PAGE_SIZE && (
        <nav aria-label="Pages" className="flex items-center justify-between border-t border-line px-4 py-3 text-sm">
          <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <span className="text-ink-secondary">
            {page * PAGE_SIZE + 1}–{Math.min(total, (page + 1) * PAGE_SIZE)} of {total}
          </span>
          <Button size="sm" disabled={(page + 1) * PAGE_SIZE >= total} onClick={() => setPage(page + 1)}>
            Next
          </Button>
        </nav>
      )}

      {cancelling && (
        <CancelDialog
          booking={cancelling}
          onClose={() => setCancelling(null)}
          onCancelled={() => {
            setCancelling(null)
            onDone(`Cancelled “${cancelling.title}” for ${cancelling.employee_name}.`)
          }}
        />
      )}
    </Panel>
  )
}

function CancelDialog({
  booking,
  onClose,
  onCancelled,
}: {
  booking: AdminBooking
  onClose: () => void
  onCancelled: () => void
}) {
  const cancel = useCancelOnBehalf()
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)
  const problem = reasonError(reason, true)

  function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (problem || cancel.isPending) return
    cancel.mutate({ booking, reason: reason.trim() }, { onSuccess: onCancelled })
  }

  return (
    <Dialog title="Cancel on the employee’s behalf" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        <div className="rounded-lg border border-line bg-canvas p-3 text-sm">
          <p className="font-semibold break-words">{booking.title}</p>
          <p className="text-ink-secondary">
            {when(booking.start_at, booking.end_at)} · {booking.room_name}
          </p>
          <p className="text-ink-secondary">Booked by {booking.employee_name}</p>
        </div>
        <TextAreaField
          label="Reason"
          hint={`${booking.employee_name} sees this reason on the booking. It is also kept in the audit trail.`}
          rows={3}
          maxLength={REASON_MAX + 50}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          error={touched ? problem : undefined}
          data-autofocus
        />
        {cancel.isError && <Alert tone="error">{errorMessage(cancel.error)}</Alert>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onClose}>Keep booking</Button>
          <Button type="submit" variant="danger" disabled={cancel.isPending}>
            {cancel.isPending ? 'Cancelling…' : 'Cancel booking'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

// --- Rooms -------------------------------------------------------------------------------

function RoomsView({ onDone }: { onDone: (message: string) => void }) {
  const rooms = useAdminRooms()
  const [editing, setEditing] = useState<AdminRoom | 'new' | null>(null)
  const [toggling, setToggling] = useState<AdminRoom | null>(null)

  return (
    <Panel
      title="Rooms"
      icon="door"
      flush
      aside={
        <Button variant="primary" size="sm" onClick={() => setEditing('new')}>
          New room
        </Button>
      }
    >
      {rooms.isPending ? (
        <Loading />
      ) : rooms.isError ? (
        <LoadError error={rooms.error} onRetry={() => void rooms.refetch()} />
      ) : rooms.data.length === 0 ? (
        <Empty>No rooms yet.</Empty>
      ) : (
        <ul className="divide-y divide-line">
          {rooms.data.map((room) => (
            <li key={room.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3.5 sm:px-5">
              <div className="min-w-0 flex-1">
                <p className="font-semibold break-words">
                  {room.name}
                  {!room.is_active && (
                    <span className="ml-2 rounded-full bg-canvas-deep px-2 py-0.5 text-xs font-semibold text-ink-secondary">
                      Inactive
                    </span>
                  )}
                </p>
                <p className="text-sm text-ink-secondary">
                  {room.capacity === null ? 'Capacity not set' : `Up to ${room.capacity} people`} ·{' '}
                  {room.upcoming_bookings} upcoming booking{room.upcoming_bookings === 1 ? '' : 's'}
                </p>
                {room.description && <p className="text-sm break-words">{room.description}</p>}
                {room.amenities.length > 0 && (
                  <p className="text-sm text-muted">{room.amenities.map(amenityLabel).join(', ')}</p>
                )}
              </div>
              <div className="flex gap-2">
                <Button size="sm" onClick={() => setEditing(room)}>
                  Edit<span className="sr-only"> {room.name}</span>
                </Button>
                <Button
                  size="sm"
                  variant={room.is_active ? 'danger-outline' : 'secondary'}
                  onClick={() => setToggling(room)}
                >
                  {room.is_active ? 'Deactivate' : 'Activate'}
                  <span className="sr-only"> {room.name}</span>
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {editing && (
        <RoomDialog
          room={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setEditing(null)
            onDone(editing === 'new' ? `Room “${saved.name}” created.` : `Room “${saved.name}” saved.`)
          }}
        />
      )}
      {toggling && (
        <ActivationDialog
          room={toggling}
          onClose={() => setToggling(null)}
          onDone={(saved) => {
            setToggling(null)
            onDone(`Room “${saved.name}” ${saved.is_active ? 'activated' : 'deactivated'}.`)
          }}
        />
      )}
    </Panel>
  )
}

function RoomDialog({
  room,
  onClose,
  onSaved,
}: {
  room: AdminRoom | null
  onClose: () => void
  onSaved: (room: AdminRoom) => void
}) {
  const save = useSaveRoom()
  const amenitiesId = useId()
  const [name, setName] = useState(room?.name ?? '')
  const [capacity, setCapacity] = useState(room?.capacity === null || !room ? '' : String(room.capacity))
  const [description, setDescription] = useState(room?.description ?? '')
  const [amenities, setAmenities] = useState<string[]>(room?.amenities ?? [])
  const [touched, setTouched] = useState(false)

  const capacityNumber = Number(capacity)
  const errors = {
    name: name.trim() ? (name.trim().length > 80 ? 'At most 80 characters.' : undefined) : 'Give the room a name.',
    capacity:
      /^\d+$/.test(capacity) && capacityNumber >= 1 && capacityNumber <= 500
        ? undefined
        : 'A whole number from 1 to 500.',
    description: description.length > 500 ? 'At most 500 characters.' : undefined,
  }
  const invalid = Object.values(errors).some(Boolean)

  function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (invalid || save.isPending) return
    const body: RoomInput = {
      name: name.trim(),
      capacity: capacityNumber,
      description: description.trim() || null,
      amenities,
    }
    save.mutate({ id: room?.id ?? null, room: body }, { onSuccess: onSaved })
  }

  return (
    <Dialog title={room ? `Edit ${room.name}` : 'New room'} onClose={onClose} size="lg">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <TextField
          label="Name"
          value={name}
          maxLength={120}
          onChange={(e) => setName(e.target.value)}
          error={touched ? errors.name : undefined}
          data-autofocus
        />
        <TextField
          label="Capacity"
          inputMode="numeric"
          value={capacity}
          onChange={(e) => setCapacity(e.target.value.trim())}
          hint="The most people the room holds. Bookings with more attendees are refused."
          error={touched ? errors.capacity : undefined}
        />
        <TextAreaField
          label="Description"
          note="optional"
          rows={3}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          error={touched ? errors.description : undefined}
        />
        <fieldset aria-describedby={amenitiesId}>
          <legend className="mb-1 text-sm font-medium">Amenities</legend>
          <p id={amenitiesId} className="sr-only">
            Choose any that the room has.
          </p>
          <div className="grid gap-1 sm:grid-cols-2">
            {Object.entries(AMENITY_LABELS).map(([code, label]) => (
              <label key={code} className="flex min-h-10 items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--color-accent)]"
                  checked={amenities.includes(code)}
                  onChange={(e) =>
                    setAmenities(e.target.checked ? [...amenities, code] : amenities.filter((a) => a !== code))
                  }
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        {room && !room.is_active && (
          <Alert tone="warning">This room is inactive: employees cannot book it until it is activated.</Alert>
        )}
        {save.isError && <Alert tone="error">{errorMessage(save.error)}</Alert>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>
            {save.isPending ? 'Saving…' : room ? 'Save changes' : 'Create room'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function ActivationDialog({
  room,
  onClose,
  onDone,
}: {
  room: AdminRoom
  onClose: () => void
  onDone: (room: AdminRoom) => void
}) {
  const change = useSetRoomActive()
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)
  const deactivating = room.is_active
  const problem = reasonError(reason, false)

  function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (problem || change.isPending) return
    change.mutate({ id: room.id, active: !deactivating, reason }, { onSuccess: onDone })
  }

  return (
    <Dialog title={`${deactivating ? 'Deactivate' : 'Activate'} ${room.name}?`} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        <p className="text-sm">
          {deactivating
            ? 'Employees will no longer see or book this room. Existing bookings are kept, not cancelled.'
            : 'Employees will be able to see and book this room again.'}
        </p>
        {deactivating && room.upcoming_bookings > 0 && (
          <Alert tone="warning">
            {room.upcoming_bookings} upcoming booking{room.upcoming_bookings === 1 ? ' stays' : 's stay'} in this
            room. Cancel them from All bookings if the room cannot be used.
          </Alert>
        )}
        <TextAreaField
          label="Reason"
          note="optional"
          hint="Kept in the audit trail."
          rows={2}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          error={touched ? problem : undefined}
          data-autofocus
        />
        {change.isError && <Alert tone="error">{errorMessage(change.error)}</Alert>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant={deactivating ? 'danger' : 'primary'} disabled={change.isPending}>
            {change.isPending ? 'Saving…' : deactivating ? 'Deactivate room' : 'Activate room'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

// --- Utilisation -------------------------------------------------------------------------

function hours(minutes: number): string {
  const value = minutes / 60
  return `${Number.isInteger(value) ? value : value.toFixed(1)} h`
}

function UtilisationView() {
  const [from, setFrom] = useState(addDays(today(), -6))
  const [to, setTo] = useState(today())
  const usage = useUtilisation(from, to)

  return (
    <Panel title="Room utilisation" icon="clock" flush>
      <div className="grid gap-3 border-b border-line p-4 sm:grid-cols-2 lg:max-w-xl">
        <TextField label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        <TextField label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
      </div>
      <p className="px-4 pt-3 text-xs text-muted sm:px-5">
        Confirmed bookings only, counted within office hours on working days. At most 92 days.
      </p>
      {!from || !to ? (
        <Empty>Choose both dates.</Empty>
      ) : usage.isPending ? (
        <Loading />
      ) : usage.isError ? (
        <LoadError error={usage.error} onRetry={() => void usage.refetch()} />
      ) : usage.data.length === 0 ? (
        <Empty>No rooms.</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead className="text-xs text-ink-secondary">
              <tr>
                <th scope="col" className="px-5 py-2 font-semibold">
                  Room
                </th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">
                  Bookings
                </th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">
                  Booked
                </th>
                <th scope="col" className="px-3 py-2 font-semibold">
                  Utilisation
                </th>
                <th scope="col" className="px-5 py-2 text-right font-semibold">
                  Avg. attendees
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {usage.data.map((row) => {
                const share = row.utilisation === null ? null : Math.round(row.utilisation * 100)
                return (
                  <tr key={row.room_id}>
                    <th scope="row" className="px-5 py-3 font-medium">
                      {row.room_name}
                      {!row.is_active && <span className="ml-1 text-muted">(inactive)</span>}
                    </th>
                    <td className="px-3 py-3 text-right tabular-nums">{row.bookings}</td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {hours(row.booked_minutes)}
                      <span className="text-muted"> of {hours(row.open_minutes)}</span>
                    </td>
                    <td className="px-3 py-3">
                      {share === null ? (
                        <span className="text-muted">No open time</span>
                      ) : (
                        <span className="flex items-center gap-2">
                          <span
                            aria-hidden="true"
                            className="h-2 w-24 overflow-hidden rounded-full bg-canvas-deep"
                          >
                            <span className="block h-full rounded-full bg-accent" style={{ width: `${share}%` }} />
                          </span>
                          <span className="tabular-nums">{share}%</span>
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-3 text-right tabular-nums">
                      {row.average_attendees === null ? '—' : row.average_attendees.toFixed(1)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}

// --- Audit trail -------------------------------------------------------------------------

const ACTION_LABELS: Record<string, string> = {
  'room.create': 'Created a room',
  'room.update': 'Edited a room',
  'room.deactivate': 'Deactivated a room',
  'room.activate': 'Activated a room',
  'booking.cancel': 'Cancelled a booking',
  'role.grant': 'Made an Office Administrator',
  'role.revoke': 'Removed an Office Administrator',
}

/** A short note on what changed; never ids or raw fields. */
function describeDetail(entry: AuditEntry): string | null {
  const detail = entry.detail
  if (entry.action === 'room.create' && typeof detail.name === 'string') return detail.name
  if (entry.action === 'room.update') {
    const fields = Object.keys(detail)
    return fields.length > 0 ? `Changed: ${fields.join(', ')}` : null
  }
  if (entry.action === 'room.deactivate' && typeof detail.upcoming_bookings === 'number') {
    return `${detail.upcoming_bookings} upcoming booking(s) kept`
  }
  return null
}

function AuditView() {
  const audit = useAuditTrail(100)
  return (
    <Panel title="Audit trail" icon="info" flush>
      {audit.isPending ? (
        <Loading />
      ) : audit.isError ? (
        <LoadError error={audit.error} onRetry={() => void audit.refetch()} />
      ) : audit.data.length === 0 ? (
        <Empty>Nothing has been changed by an administrator yet.</Empty>
      ) : (
        <ol className="divide-y divide-line">
          {audit.data.map((entry) => {
            const detail = describeDetail(entry)
            return (
              <li key={entry.id} className="px-4 py-3 text-sm sm:px-5">
                <p>
                  <span className="font-semibold">{entry.actor_name ?? 'Owner (operator tool)'}</span>{' '}
                  {(ACTION_LABELS[entry.action] ?? entry.action).toLowerCase()}
                  {detail && <span className="text-ink-secondary"> · {detail}</span>}
                </p>
                <p className="text-xs text-muted">
                  {formatDayShort(officeDay(entry.created_at))}, {formatTime(entry.created_at)}
                </p>
                {entry.reason && <p className="mt-0.5">Reason: {entry.reason}</p>}
              </li>
            )
          })}
        </ol>
      )}
    </Panel>
  )
}
