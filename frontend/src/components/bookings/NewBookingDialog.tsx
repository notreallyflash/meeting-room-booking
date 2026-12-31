import { useRef, useState, type FocusEvent, type FormEvent } from 'react'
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
import { useErrorFocus } from '../../lib/useErrorFocus'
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

/** Gap kept between what the focused field shows and the pinned actions. */
const ACTIONS_GAP_PX = 12

/**
 * How far to scroll so a focused field, and the hint or error that describes it
 * (aria-describedby), end ACTIONS_GAP_PX above the pinned actions; 0 if they already do.
 * Never so far that the field's own top would leave the top of the dialog.
 */
function scrollToClearActions(field: Element, actions: Element, dialog: Element | null): number {
  const form = actions.closest('form') ?? field.ownerDocument
  const described = (field.getAttribute('aria-describedby') ?? '')
    .split(/\s+/)
    .filter(Boolean)
    .map((id) => form.querySelector(`[id="${CSS.escape(id)}"]`))
    .filter((element): element is Element => element !== null)
  const bottom = Math.max(...[field, ...described].map((element) => element.getBoundingClientRect().bottom))
  const hidden = bottom - actions.getBoundingClientRect().top + ACTIONS_GAP_PX
  if (hidden <= 0) return 0
  const room = dialog ? field.getBoundingClientRect().top - dialog.getBoundingClientRect().top : hidden
  return Math.max(0, Math.min(hidden, room))
}

/**
 * Phones pin the form's actions to the dialog's bottom. The browser scrolls a focused field
 * into view without knowing that, so it can stop behind them, its hint even more so: scroll
 * both clear. Wider screens keep the actions in the flow, below every field and hint, so
 * this does nothing there.
 */
function keepClearOfActions(event: FocusEvent<HTMLFormElement>) {
  const field = event.target
  const actions = event.currentTarget.querySelector('[data-dialog-actions]')
  if (!actions || actions.contains(field)) return
  // After the browser's own scroll into view, which follows the focus.
  requestAnimationFrame(() => {
    const dialog = field.closest('dialog')
    const top = scrollToClearActions(field, actions, dialog)
    if (top > 0) dialog?.scrollBy?.({ top })
  })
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
  /**
   * The time is the employee's own: picked in the lists, clicked on the schedule, or cleared
   * by a conflict. The form then never puts another time in its place; a time no longer
   * offered leaves the field empty until the employee chooses again.
   */
  const [timeIsChosen, setTimeIsChosen] = useState(initialStart !== undefined)
  const [attendees, setAttendees] = useState('')
  const [errors, setErrors] = useState<FormErrors>({})
  /** The name of the room the last request was for, for its error message. */
  const [requestedRoom, setRequestedRoom] = useState('')
  /**
   * Set the moment a booking is sent, before React shows it as saving, so a second submit
   * in the same instant is refused too. Released when that request has settled.
   */
  const sending = useRef(false)
  const form = useRef<HTMLFormElement>(null)
  // A refused booking (a conflict, say) takes focus to its message; a failed check, to its field.
  const focusFirstInvalid = useErrorFocus(form, create.error)
  // While a booking is being saved, what it is for (room, date, time) cannot change.
  const saving = create.isPending

  /**
   * Every way of closing comes here (Close, the corner button, Escape, the backdrop). While a
   * booking is being saved the dialog stays open, so its confirmation or its error is shown.
   */
  function close() {
    if (sending.current || create.isPending) return
    onClose()
  }

  // A room that has left the list (deactivated meanwhile) falls back to the first one.
  const roomList = rooms.data ?? []
  const room = roomList.find((item) => item.id === roomChoice) ?? roomList[0]
  const capacity = room?.capacity ?? null

  const dayIsValid = isValidDay(day)
  const availability = useAvailability(dayIsValid ? day : initialDay, room?.id)
  const data = dayIsValid ? availability.data : undefined
  const slot = data?.slot_minutes ?? 30

  // Options follow the latest availability. Until the employee chooses, the form offers the
  // first free start and a default end; a chosen time is never replaced (see timeIsChosen).
  const ranges = data ? bookableRanges(data, now) : []
  const starts = startOptions(ranges, slot)
  const start =
    startChoice !== null && starts.includes(startChoice) ? startChoice : timeIsChosen ? null : (starts[0] ?? null)
  const ends = start === null ? [] : endOptions(ranges, start, slot)
  const end =
    endChoice !== null && ends.includes(endChoice)
      ? endChoice
      : start === null || (timeIsChosen && endChoice !== null)
        ? null
        : defaultEnd(ends, start)
  // The only time that can be booked: one shown in the lists, taken from this room's and day's
  // times as last loaded, with nothing still loading (after a conflict the times are being
  // refreshed, and a time picked from the old list may be gone). Book and submit both use it.
  const timesLoaded = dayIsValid && !!data && availability.isSuccess && !availability.isFetching
  const timeIsValid =
    timesLoaded && start !== null && starts.includes(start) && end !== null && endOptions(ranges, start, slot).includes(end)
  // A chosen time that is no longer offered, while other times are: the employee chooses again.
  const timeMissing = timeIsChosen && !!data && starts.length > 0 && (start === null || end === null)

  let unavailable: string | null = null
  if (rooms.data && !room) unavailable = 'No rooms are available to book.'
  else if (!dayIsValid) unavailable = 'Choose a valid date.'
  else if (day < today()) unavailable = 'This date has passed. Choose today or a later date.'
  else if (data && !data.is_working_day) unavailable = "The room can't be booked on this day."
  else if (data && starts.length === 0) unavailable = 'No time is available on this date.'

  function submit(event: FormEvent) {
    event.preventDefault()
    // A second click or Enter while saving does nothing, even before the button shows it.
    if (sending.current || create.isPending) return

    const found: FormErrors = {}
    const cleanTitle = title.trim()
    if (!cleanTitle) found.title = 'Enter a title for the booking.'
    else if (cleanTitle.length > TITLE_MAX) found.title = `Use at most ${TITLE_MAX} characters.`
    if (description.trim().length > DESCRIPTION_MAX) {
      found.description = `Use at most ${DESCRIPTION_MAX} characters.`
    }
    if (!unavailable && timesLoaded && !timeIsValid) {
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
    if (Object.keys(found).length > 0) focusFirstInvalid()
    // Never sent without a time offered right now, whatever the state of the Book button.
    if (unavailable || !room || Object.keys(found).length > 0 || !timeIsValid || start === null || end === null) return

    const request: BookingCreate = {
      title: cleanTitle,
      description: description.trim() || null,
      start_at: toApiInstant(start),
      end_at: toApiInstant(end),
      room_id: room.id,
    }
    if (count) request.attendee_count = Number(count)
    setRequestedRoom(room.name)
    sending.current = true
    create.mutate(request, {
      onSettled: () => {
        sending.current = false
      },
      onSuccess: onBooked,
      onError: (error) => {
        // A conflict: the time sent can no longer be booked. It is cleared, and nothing takes
        // its place: Book stays off until the employee chooses another time.
        if (error instanceof ApiError && error.kind === 'conflict') {
          setStartChoice(null)
          setEndChoice(null)
          setTimeIsChosen(true)
        }
      },
    })
  }

  let failure: string | null = null
  if (create.isError) {
    const error = create.error
    if (error instanceof ApiError && error.kind === 'conflict') {
      failure =
        error.message === ROOM_NOT_BOOKABLE
          ? `${requestedRoom} is no longer available for booking. Please choose another room.`
          : timesLoaded && starts.length === 0
            ? // Nothing left to choose from: say so, rather than ask for another time.
              `That time has just been booked by someone else, and no other time is free in ${requestedRoom} on this date. Choose another date${roomList.length > 1 ? ' or room' : ''}.`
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
    <Dialog title={`Book ${room?.name ?? 'a room'}`} onClose={close} closeDisabled={saving} size="lg">
      <form ref={form} onSubmit={submit} noValidate onFocus={keepClearOfActions} className="space-y-4">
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
            disabled={saving}
            onChange={(event) => {
              // Never while saving: reset() would detach the dialog from the request in flight
              // (its result would be lost, and Book would come back on for a second booking).
              if (create.isPending) return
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
          disabled={saving}
          onChange={(event) => {
            setDay(event.target.value)
            // Another day starts afresh, as on opening: its first free time, shown in the lists.
            setStartChoice(null)
            setEndChoice(null)
            setTimeIsChosen(false)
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
              disabled={!data || saving}
              onChange={(event) => {
                const next = Number(event.target.value)
                setStartChoice(next)
                // The end shown for this start is fixed now, so a later refresh cannot move it.
                setEndChoice(defaultEnd(endOptions(ranges, next, slot), next))
                setTimeIsChosen(true)
                setErrors((current) => ({ ...current, time: undefined }))
              }}
              error={
                errors.time ??
                (timeMissing
                  ? (startChoice !== null && start === null) || (endChoice !== null && end === null)
                    ? 'The time you chose is not available. Choose another time.'
                    : 'Choose a start and end time.'
                  : undefined)
              }
            >
              {!data && <option value="">Loading…</option>}
              {data && start === null && (
                <option value="" disabled>
                  Choose a time
                </option>
              )}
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
              disabled={!data || start === null || saving}
              onChange={(event) => {
                // Choosing an end confirms the start shown with it.
                setStartChoice(start)
                setEndChoice(Number(event.target.value))
                setTimeIsChosen(true)
                setErrors((current) => ({ ...current, time: undefined }))
              }}
            >
              {!data && <option value="">Loading…</option>}
              {data && end === null && (
                <option value="" disabled>
                  {start === null ? 'Choose a start first' : 'Choose a time'}
                </option>
              )}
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

        {/* Phones: the two actions share one row, pinned to the bottom of the dialog while the
            form scrolls behind it, so Book and Close are always in reach. Wider: right-aligned,
            primary last, in the flow. */}
        <div
          data-dialog-actions
          className="flex gap-2 border-t border-line pt-4 max-sm:sticky max-sm:bottom-0 max-sm:z-10 max-sm:-mx-5 max-sm:-mb-5 max-sm:bg-surface max-sm:px-5 max-sm:pb-5 sm:justify-end [&>*]:max-sm:flex-1"
        >
          <Button onClick={close} disabled={saving} className="w-full sm:w-auto">
            Close
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={create.isPending || !!unavailable || !room || !timeIsValid}
            className="w-full sm:w-auto"
          >
            {create.isPending ? 'Booking…' : 'Book room'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
