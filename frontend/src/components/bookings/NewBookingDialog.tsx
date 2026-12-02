import { useState, type FormEvent } from 'react'
import { useAvailability } from '../../api/availability'
import { useCreateBooking } from '../../api/bookings'
import { ApiError, errorMessage } from '../../api/client'
import type { Booking } from '../../api/types'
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

interface NewBookingDialogProps {
  /** The room's name from the schedule, for the title; read from the day's data otherwise. */
  roomName?: string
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
}

/**
 * The booker is always the signed-in employee: the form has no "who" field and
 * the server ignores the client on that point.
 *
 * Start and end are chosen from lists built from the day's free time, so an
 * overlapping, backwards, past or off-grid selection cannot be made.
 */
export function NewBookingDialog({
  roomName,
  initialDay,
  initialStart,
  onClose,
  onBooked,
}: NewBookingDialogProps) {
  const now = useNow()
  const create = useCreateBooking()

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [day, setDay] = useState(initialDay)
  const [startChoice, setStartChoice] = useState<number | null>(initialStart ?? null)
  const [endChoice, setEndChoice] = useState<number | null>(null)
  const [errors, setErrors] = useState<FormErrors>({})

  const dayIsValid = isValidDay(day)
  const availability = useAvailability(dayIsValid ? day : initialDay)
  const data = dayIsValid ? availability.data : undefined
  const slot = data?.slot_minutes ?? 30

  // Options follow the latest availability; choices that are no longer possible fall back.
  const ranges = data ? bookableRanges(data, now) : []
  const starts = startOptions(ranges, slot)
  const start = startChoice !== null && starts.includes(startChoice) ? startChoice : (starts[0] ?? null)
  const ends = start === null ? [] : endOptions(ranges, start, slot)
  const end = endChoice !== null && ends.includes(endChoice) ? endChoice : defaultEnd(ends, start ?? 0)

  let unavailable: string | null = null
  if (!dayIsValid) unavailable = 'Choose a valid date.'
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
    setErrors(found)
    if (unavailable || Object.keys(found).length > 0 || start === null || end === null) return

    create.mutate(
      {
        title: cleanTitle,
        description: description.trim() || null,
        start_at: toApiInstant(start),
        end_at: toApiInstant(end),
      },
      { onSuccess: onBooked },
    )
  }

  let failure: string | null = null
  if (create.isError) {
    failure =
      create.error instanceof ApiError && create.error.kind === 'conflict'
        ? 'That time has just been booked by someone else. The available times have been updated, so please choose another.'
        : errorMessage(create.error)
  }

  const endLabel = (at: number) => {
    const nextDay = start !== null && officeDay(at) !== officeDay(start) ? ', next day' : ''
    return `${formatEndTime(at)} (${formatDuration(minutesBetween(start ?? at, at))}${nextDay})`
  }

  return (
    <Dialog title={`Book ${roomName ?? data?.room_name ?? 'the room'}`} onClose={onClose} size="lg">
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

        {availability.isError && dayIsValid ? (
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
            disabled={create.isPending || !!unavailable}
            className="w-full sm:w-auto"
          >
            {create.isPending ? 'Booking…' : 'Book room'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
