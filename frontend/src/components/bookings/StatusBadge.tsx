import type { BookingStatus } from '../../api/types'
import { Icon, type IconName } from '../ui/Icon'

interface StatusBadgeProps {
  status: BookingStatus | undefined
  ended: boolean
  /** Confirmed and happening right now. */
  inProgress?: boolean
}

/**
 * Status in words and an icon, never colour alone. Confirmed and In progress are
 * coloured; Ended and Cancelled are normal outcomes, so they are neutral rather than alarming.
 */
export function StatusBadge({ status, ended, inProgress = false }: StatusBadgeProps) {
  let label = 'Confirmed'
  let icon: IconName = 'check'
  let style = 'border-success/30 bg-success-soft text-success'
  if (status === 'cancelled') {
    label = 'Cancelled'
    icon = 'close'
    style = 'border-line-strong bg-surface text-ink-secondary'
  } else if (inProgress && !ended) {
    label = 'In progress'
    icon = 'clock'
    style = 'border-accent/30 bg-accent-soft text-accent'
  } else if (ended) {
    label = 'Ended'
    icon = 'clock'
    style = 'border-line bg-canvas text-ink-secondary'
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${style}`}
    >
      <Icon name={icon} size={12} />
      {label}
    </span>
  )
}
