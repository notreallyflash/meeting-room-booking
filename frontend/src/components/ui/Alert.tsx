import type { ReactNode } from 'react'

type Tone = 'error' | 'warning' | 'success' | 'info'

const TONE: Record<Tone, string> = {
  error: 'border-danger/30 bg-danger-soft text-danger',
  // Something cannot be done here (a past date, a day the room is closed), not a failure.
  warning: 'border-warning/30 bg-warning-soft text-warning',
  success: 'border-success/30 bg-success-soft text-success',
  info: 'border-line bg-surface text-ink-secondary',
}

interface AlertProps {
  tone?: Tone
  children: ReactNode
  /** Optional action shown on the right, e.g. a Retry or Dismiss button. */
  action?: ReactNode
  className?: string
}

/** Errors interrupt screen readers (role=alert); other messages are announced politely. */
export function Alert({ tone = 'info', children, action, className = '' }: AlertProps) {
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm ${TONE[tone]} ${className}`}
    >
      <div className="min-w-0 py-0.5">{children}</div>
      {action}
    </div>
  )
}
