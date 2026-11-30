import type { BookingStatus } from '../../api/types'

interface StatusBadgeProps {
  status: BookingStatus | undefined
  ended: boolean
}

/** Status in words, never colour alone. */
export function StatusBadge({ status, ended }: StatusBadgeProps) {
  let label = 'Confirmed'
  let style = 'border-available/30 bg-success-soft text-available'
  if (status === 'cancelled') {
    label = 'Cancelled'
    style = 'border-danger/30 bg-danger-soft text-danger'
  } else if (ended) {
    label = 'Ended'
    style = 'border-line bg-booked text-muted'
  }
  return (
    <span className={`inline-block rounded-full border px-2 py-0.5 text-xs font-medium ${style}`}>
      {label}
    </span>
  )
}
