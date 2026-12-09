import { useState, type FormEvent } from 'react'
import { useAvailability } from '../../api/availability'
import { useCreateBooking } from '../../api/bookings'
import { ApiError, errorMessage } from '../../api/client'
import { useRooms } from '../../api/rooms'
import type { Booking, BookingCreate, Room } from '../../api/types'
import { capacityLabel } from '../../lib/rooms'
import { bookableRanges, defaultEnd, endOptions, startOptions } from '../../lib/schedule'
import {
  formatDay,
  formatDuration,
  formatEndTime,
  formatTime,
  isValidDay,
  minutesBetween,
  officeDay,
  toApiInstant,
  today,
} from '../../lib/time'
import { useNow } from '../../lib/useNow'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { SelectField, TextAreaField, TextField } from '../ui/Field'

const TITLE_MAX = 200 // matches the backend limits
const DESCRIPTION_MAX = 2000
/** backend/app/api/bookings.py: the 409 for a deactivated room, as opposed to a time conflict. */
const ROOM_NOT_BOOKABLE = 'This room is not available for booking.'

/** 'Meeting Room (up to 10 people)'; just the name while the capacity is unknown. */
function roomOption(room: Room): string {
  const capacity = capacityLabel(room)
  return capacity ? `${room.name} (${capacity.toLowerCase()})` : room.name
}

interface NewBookingDialogProps {
  /** The room shown on the schedule, preselected; the first room otherwise. */
  initialRoomId?: string
  initialDay: string
  /** Preselected start, as epoch milliseconds (from clicking a free slot). */
  initialStart?: number
  onClose: () => void
  onBooked: (booking: Booking) => void
}

interface FormErrors {
  title?: string
  description?: string
  time?: string
  attendees?: string
}

/**
 * The booker is always the signed-in employee: the form has no "who" field and
 * the server ignores the client on that point.
 *
 * Start and end are chosen from lists built from the chosen room's free time
 * that day, so an overlapping, backwards, past or off-grid selection cannot be made.
 *
 * The attendee count is optional, and offered only for a room with a known
 * capacity: the server refuses any count for a room whose capacity is unknown.
 */
export function NewBookingDialog({
  initialRoomId,
  initialDay,
  initialStart,
  onClose,
  onBooked,
}: NewBookingDialogProps) {
  const now = useNow()
  const create = useCreateBooking()
  const rooms = useRooms()

  const [roomChoice, setRoomChoice] = useState(initialRoomId)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [day, setDay] = useState(initialDay)
  const [startChoice, setStartChoice] = useState<number | null>(initialStart ?? null)
  const [endChoice, setEndChoice] = useState<number | null>(null)
  const [attendees, setAttendees] = useState('')
  const [errors, setErrors] = useState<FormErrors>({})
  /** The name of the room the last request was for, for its error message. */
  const [requestedRoom, setRequestedRoom] = useState('')

  // A room that has left the list (deactivated meanwhile) falls back to the first one.
  const roomList = rooms.data ?? []
  const room = roomList.find((item) => item.id === roomChoice) ?? roomList[0]
  const capacity = room?.capacity ?? null

  const dayIsValid = isValidDay(day)
  const availability = useAvailability(dayIsValid ? day : initialDay, room?.id)
  const data = dayIsValid ? availability.data : undefined
  const slot = data?.slot_minutes ?? 30

  // Options follow the latest availability; choices that are no longer possible fall back.
  const ranges = data ? bookableRanges(data, now) : []
  const starts = startOptions(ranges, slot)
  const start = startChoice !== null && starts.includes(startChoice) ? startChoice : (starts[0] ?? null)
  const ends = start === null ? [] : endOptions(ranges, start, slot)
  const end = endChoice !== null && ends.includes(endChoice) ? endChoice : defaultEnd(ends, start ?? 0)

  let unavailable: string | null = null
  if (rooms.data && !room) unavailable = 'No rooms are available to book.'
  else if (!dayIsValid) unavailable = 'Choose a valid date.'
  else if (day < today()) unavailable = 'This date has passed. Choose today or a later date.'
  else if (data && !data.is_working_day) unavailable = "The room can't be booked on this day."
  else if (data && starts.length === 0) unavailable = 'No time is available on this date.'

  function submit(event: FormEvent) {
    event.preventDefault()
    if (create.isPending) return // a second click or Enter while saving does nothing

    const found: FormErrors = {}
    const cleanTitle = title.trim()
    if (!cleanTitle) found.title = 'Enter a title for the booking.'
    else if (cleanTitle.length > TITLE_MAX) found.title = `Use at most ${TITLE_MAX} characters.`
    if (description.trim().length > DESCRIPTION_MAX) {
      found.description = `Use at most ${DESCRIPTION_MAX} characters.`
    }
    if (!unavailable && (start === null || end === null)) {
      found.time = 'Choose a start and end time.'
    }
    // Only for a room with a known capacity; anything typed for another room is ignored.
    const count = capacity === null ? '' : attendees.trim()
    if (capacity !== null && count) {
      if (!/^\d+$/.test(count) || Number(count) < 1) {
        found.attendees = 'Enter a whole number of people, or leave it empty.'
      } else if (Number(count) > capacity) {
        found.attendees = `${room!.name} holds at most ${capacity} people.`
      }
    }
    setErrors(found)
    if (unavailable || !room || Object.keys(found).length > 0 || start === null || end === null) return

    const request: BookingCreate = {
      title: cleanTitle,
      description: description.trim() || null,
      start_at: toApiInstant(start),
      end_at: toApiInstant(end),
      room_id: room.id,
    }
    if (count) request.attendee_count = Number(count)
    setRequestedRoom(room.name)
    create.mutate(request, { onSuccess: onBooked })
  }

  let failure: string | null = null
  if (create.isError) {
    const error = create.error
    if (error instanceof ApiError && error.kind === 'conflict') {
      failure =
        error.message === ROOM_NOT_BOOKABLE
          ? `${requestedRoom} is no longer available for booking. Please choose another room.`
          : `That time has just been booked by someone else. The available times in ${requestedRoom} have been updated, so please choose another.`
    } else {
      // Capacity and other rules are explained in the server's own words.
      failure = errorMessage(error)
    }
  }

  const endLabel = (at: number) => {
    const nextDay = start !== null && officeDay(at) !== officeDay(start) ? ', next day' : ''
    return `${formatEndTime(at)} (${formatDuration(minutesBetween(start ?? at, at))}${nextDay})`
  }

  return (
    <Dialog title={`Book ${room?.name ?? 'a room'}`} onClose={onClose} size="lg">
      <form onSubmit={submit} noValidate className="space-y-4">
        {failure && <Alert tone="error">{failure}</Alert>}
        <TextField
          label="Title"
          name="title"
          data-autofocus
          maxLength={TITLE_MAX}
          placeholder="e.g. Weekly team meeting"
          hint="Everyone can see the title on the schedule."
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          error={errors.title}
        />
        {/* A choice only when there is one: with a single room, the title names it. */}
        {room && roomList.length > 1 && (
          <SelectField
            label="Room"
            name="room"
            value={room.id}
            onChange={(event) => {
              setRoomChoice(event.target.value)
              setErrors((current) => ({ ...current, time: undefined, attendees: undefined }))
              create.reset() // an earlier conflict was about the other room
            }}
          >
            {roomList.map((item) => (
              <option key={item.id} value={item.id}>
                {roomOption(item)}
              </option>
            ))}
          </SelectField>
        )}
        <TextField
          label="Date"
          type="date"
          name="date"
          min={today()}
          value={day}
          onChange={(event) => {
            setDay(event.target.value)
            setErrors((current) => ({ ...current, time: undefined }))
          }}
          hint={dayIsValid ? formatDay(day) : undefined}
        />

        {rooms.isError ? (
          <Alert
            tone="error"
            action={
              <Button size="sm" onClick={() => rooms.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(rooms.error)}
          </Alert>
        ) : availability.isError && dayIsValid ? (
          <Alert
            tone="error"
            action={
              <Button size="sm" onClick={() => availability.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(availability.error)}
          </Alert>
        ) : unavailable ? (
          <Alert tone="warning">{unavailable}</Alert>
        ) : (
          // Side by side from 640px; stacked on phones, where long end labels need the width.
          <div className="grid gap-4 sm:grid-cols-2 sm:gap-3">
            <SelectField
              label="Start"
              name="start"
              value={start ?? ''}
              disabled={!data}
              onChange={(event) => {
                setStartChoice(Number(event.target.value))
                setEndChoice(null)
              }}
              error={errors.time}
            >
              {!data && <option value="">Loading…</option>}
              {starts.map((at) => (
                <option key={at} value={at}>
                  {formatTime(at)}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="End"
              name="end"
              value={end ?? ''}
              disabled={!data}
              onChange={(event) => setEndChoice(Number(event.target.value))}
            >
              {!data && <option value="">Loading…</option>}
              {ends.map((at) => (
                <option key={at} value={at}>
                  {endLabel(at)}
                </option>
              ))}
            </SelectField>
          </div>
        )}

        {capacity !== null && (
          <TextField
            label="Attendees"
            note="optional"
            name="attendees"
            type="number"
            inputMode="numeric"
            min={1}
            max={capacity}
            step={1}
            className="sm:max-w-40"
            value={attendees}
            onChange={(event) => {
              setAttendees(event.target.value)
              setErrors((current) => ({ ...current, attendees: undefined }))
            }}
            error={errors.attendees}
            hint={`${room!.name} holds up to ${capacity} people.`}
          />
        )}

        <TextAreaField
          label="Description"
          note="optional"
          name="description"
          rows={3}
          maxLength={DESCRIPTION_MAX}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          error={errors.description}
          hint="Only you can see the description."
        />

        {/* Phones: full-width buttons, primary on top. Wider: right-aligned, primary last. */}
        <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
          <Button onClick={onClose} className="w-full sm:w-auto">
            Close
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={create.isPending || !!unavailable || !room}
            className="w-full sm:w-auto"
          >
            {create.isPending ? 'Booking…' : 'Book room'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
