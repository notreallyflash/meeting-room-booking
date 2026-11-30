import { useState, type ReactNode } from 'react'
import { useBooking, useCancelBooking } from '../../api/bookings'
import { errorMessage } from '../../api/client'
import {
  formatDay,
  formatDuration,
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
  onCancelled: (booking: BookingSummary) => void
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
  const cancel = useCancelBooking()

  // The owner can load the full record (description, current status). For
  // someone else's booking the server shares only what the schedule shows.
  const full = useBooking(booking.id, booking.is_mine)
  const status = full.data?.status ?? booking.status
  const description = full.data ? full.data.description : booking.description
  const startAt = full.data?.start_at ?? booking.start_at
  const endAt = full.data?.end_at ?? booking.end_at

  const ended = Date.parse(endAt) <= now
  const cancellable = booking.is_mine && canCancel(status, endAt, now)
  // Ending exactly at midnight still belongs to the day it started on.
  const endsNextDay = officeDay(endAt) !== officeDay(startAt) && formatTime(endAt) !== '00:00'

  return (
    <Dialog title={booking.title} onClose={onClose}>
      <dl className="divide-y divide-line border-y border-line">
        <Row label="Date">{formatDay(officeDay(startAt))}</Row>
        <Row label="Time">
          {formatTimeRange(startAt, endAt)}
          {endsNextDay && ' (next day)'}
          <span className="text-muted"> · {formatDuration(minutesBetween(startAt, endAt))}</span>
        </Row>
        <Row label="Booked by">
          {booking.booked_by}
          {booking.is_mine && <span className="text-muted"> (you)</span>}
        </Row>
        <Row label="Status">
          <StatusBadge status={status} ended={ended} />
        </Row>
        {booking.is_mine && (
          <Row label="Description">
            {full.isPending && description === undefined ? (
              <span className="text-muted">Loading…</span>
            ) : description ? (
              <span className="whitespace-pre-wrap">{description}</span>
            ) : (
              <span className="text-muted">None</span>
            )}
          </Row>
        )}
      </dl>

      {cancel.isError && (
        <Alert tone="error" className="mt-4">
          {errorMessage(cancel.error)}
        </Alert>
      )}

      {confirming ? (
        <div className="mt-4 rounded-md border border-line bg-canvas p-3">
          <p className="text-sm font-medium">Cancel this booking?</p>
          <p className="mt-1 text-sm text-muted">
            The time will become available for others to book. This cannot be undone.
          </p>
          <div className="mt-3 flex justify-end gap-2">
            <Button onClick={() => setConfirming(false)} disabled={cancel.isPending} autoFocus>
              Keep booking
            </Button>
            <Button
              variant="danger"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate(booking.id, { onSuccess: () => onCancelled(booking) })}
            >
              {cancel.isPending ? 'Cancelling…' : 'Yes, cancel booking'}
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-5 flex justify-between gap-2">
          {cancellable ? (
            <Button onClick={() => setConfirming(true)} className="text-danger">
              Cancel booking
            </Button>
          ) : (
            <span />
          )}
          <Button onClick={onClose}>Close</Button>
        </div>
      )}
    </Dialog>
  )
}
