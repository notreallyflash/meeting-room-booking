import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useBooking, useCancelBooking, useRetryCalendarSync } from '../../api/bookings'
import { errorMessage } from '../../api/client'
import { useRooms } from '../../api/rooms'
import type { CalendarSyncStatus } from '../../api/types'
import { calendarSyncLabel } from '../../lib/calendarSync'
import { peopleLabel, roomNameFor } from '../../lib/rooms'
import {
  formatDay,
  formatDuration,
  formatEndTime,
  formatTime,
  formatTimeRange,
  minutesBetween,
  officeDay,
} from '../../lib/time'
import { useNow } from '../../lib/useNow'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { StatusBadge } from './StatusBadge'
import { canCancel, type BookingSummary } from './summary'

interface BookingDetailsDialogProps {
  booking: BookingSummary
  onClose: () => void
  /** calendarSync: where the cancelled booking's Google Calendar event stands. */
  onCancelled: (booking: BookingSummary, calendarSync: CalendarSyncStatus) => void
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2 py-2">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="text-sm break-words">{children}</dd>
    </div>
  )
}

export function BookingDetailsDialog({ booking, onClose, onCancelled }: BookingDetailsDialogProps) {
  const now = useNow()
  const [confirming, setConfirming] = useState(false)
  const confirmId = useId()
  const cancel = useCancelBooking()
  const retry = useRetryCalendarSync()
  const rooms = useRooms()

  // The owner can load the full record (description, current status). For
  // someone else's booking the server shares only what the schedule shows.
  const full = useBooking(booking.id, booking.is_mine)
  const status = full.data?.status ?? booking.status
  const description = full.data ? full.data.description : booking.description
  const startAt = full.data?.start_at ?? booking.start_at
  const endAt = full.data?.end_at ?? booking.end_at
  const roomName = roomNameFor(rooms.data, full.data?.room_id ?? booking.room_id)
  const attendees = full.data ? full.data.attendee_count : booking.attendee_count
  const calendarSync = full.data?.calendar_sync
  const calendarLabel = calendarSyncLabel(calendarSync, status === 'cancelled')

  const ended = Date.parse(endAt) <= now
  const started = Date.parse(startAt) <= now
  const cancellable = booking.is_mine && canCancel(status, endAt, now)
  // Ending exactly at midnight still belongs to the day it started on.
  const endsNextDay = officeDay(endAt) !== officeDay(startAt) && formatTime(endAt) !== '00:00'
  // How far a booking in progress still runs: "11:30", "midnight tonight", "01:00 the next day".
  const remainingUntil =
    formatEndTime(endAt) === 'midnight' ? 'midnight tonight' : `${formatTime(endAt)}${endsNextDay ? ' the next day' : ''}`

  return (
    <Dialog title={booking.title} onClose={onClose}>
      <dl className="divide-y divide-line border-y border-line">
        <Row label="Date">{formatDay(officeDay(startAt))}</Row>
        <Row label="Time">
          {formatTimeRange(startAt, endAt)}
          {endsNextDay && ' (next day)'}
          <span className="text-muted"> · {formatDuration(minutesBetween(startAt, endAt))}</span>
        </Row>
        {roomName && <Row label="Room">{roomName}</Row>}
        <Row label="Booked by">
          {booking.booked_by}
          {booking.is_mine && <span className="text-muted"> (you)</span>}
        </Row>
        {/* Only the owner's own record has it; left out when it was not given. */}
        {typeof attendees === 'number' && <Row label="Attendees">{peopleLabel(attendees)}</Row>}
        <Row label="Status">
          <StatusBadge status={status} ended={ended} inProgress={started} />
        </Row>
        {/* An Office Administrator cancelled it on the owner's behalf: the reason they gave. */}
        {full.data?.cancelled_by_office && (
          <Row label="Cancelled by">
            The office
            {full.data.cancel_reason && (
              <span className="block whitespace-pre-wrap text-ink-secondary">Reason: {full.data.cancel_reason}</span>
            )}
          </Row>
        )}
        {/* Only the owner's own record has it; not shown when sync is off. */}
        {booking.is_mine && calendarLabel && (
          <Row label="Google Calendar">
            {/* polite: a state reached while the dialog is open (polling, retry) is announced */}
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1" aria-live="polite">
              <span
                className={calendarSync === 'failed' ? 'font-medium text-danger' : undefined}
                data-calendar-sync={calendarSync ?? undefined}
              >
                {calendarLabel}
              </span>
              {(calendarSync === 'failed' || calendarSync === 'pending') && (
                <Button size="sm" disabled={retry.isPending} onClick={() => retry.mutate(booking.id)}>
                  {retry.isPending ? 'Trying…' : 'Try again'}
                </Button>
              )}
            </span>
          </Row>
        )}
        {booking.is_mine && (
          <Row label="Description">
            {full.isPending && description === undefined ? (
              <span className="text-muted">Loading…</span>
            ) : description ? (
              <span className="whitespace-pre-wrap">{description}</span>
            ) : (
              <span className="text-muted">No description</span>
            )}
          </Row>
        )}
      </dl>

      {cancel.isError && (
        <Alert tone="error" className="mt-4">
          {errorMessage(cancel.error)}
        </Alert>
      )}
      {retry.isError && (
        <Alert tone="error" className="mt-4">
          {errorMessage(retry.error)}
        </Alert>
      )}
      {/* Only while it is still true: a later refresh may show the calendar caught up. */}
      {retry.isSuccess && retry.data.calendar_sync === 'failed' && calendarSync === 'failed' && (
        <Alert tone="error" className="mt-4">
          Google Calendar still could not be updated. The booking itself is saved; try again later.
        </Alert>
      )}

      {confirming ? (
        // A second, explicit step, visually separate from closing the dialog.
        <div
          role="group"
          aria-labelledby={confirmId}
          className="mt-5 rounded-lg border border-danger/30 bg-danger-soft p-4"
        >
          <p id={confirmId} className="font-semibold text-danger">
            Cancel this booking?
          </p>
          <p className="mt-1 text-ink-secondary">
            {/* Once it has started, only what is left of it is freed. An end at 00:00 reads
                "midnight tonight": "until 00:00" could look as if it were already over. */}
            {started
              ? `The rest of this booking, until ${remainingUntil}, will become free for others to book.`
              : `${formatTimeRange(startAt, endAt)} will become free for others to book.`}{' '}
            This cannot be undone.
          </p>
          <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              onClick={() => setConfirming(false)}
              disabled={cancel.isPending}
              autoFocus
              className="w-full sm:w-auto"
            >
              Keep booking
            </Button>
            <Button
              variant="danger"
              disabled={cancel.isPending}
              onClick={() =>
                cancel.mutate(booking.id, {
                  onSuccess: (cancelled) => onCancelled(booking, cancelled.calendar_sync ?? 'disabled'),
                })
              }
              className="w-full sm:w-auto"
            >
              {cancel.isPending ? 'Cancelling…' : 'Yes, cancel booking'}
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
          {cancellable ? (
            <Button
              variant="danger-outline"
              onClick={() => setConfirming(true)}
              className="w-full sm:w-auto"
            >
              Cancel booking
            </Button>
          ) : (
            <span className="hidden sm:block" />
          )}
          <span className="flex flex-col-reverse gap-2 sm:flex-row">
            <Button onClick={onClose} className="w-full sm:w-auto">
              Close
            </Button>
            {/* Own bookings only: the workspace is private to its booker. Opening it creates nothing. */}
            {booking.is_mine && (
              <Link
                to={`/bookings/${booking.id}/meeting`}
                data-has-workspace={full.data?.has_workspace ?? undefined}
                className="inline-flex h-11 w-full items-center justify-center rounded-md bg-accent px-4 text-sm font-semibold whitespace-nowrap text-on-accent hover:bg-accent-strong sm:h-9 sm:w-auto sm:px-3.5"
              >
                {full.data?.has_workspace || started ? 'Meeting notes' : 'Prepare meeting'}
              </Link>
            )}
          </span>
        </div>
      )}
    </Dialog>
  )
}
