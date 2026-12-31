import { useEffect, useRef, useState } from 'react'
import { Button } from './Button'
import { Icon, type IconName } from './Icon'

const AUTO_DISMISS_MS = 8_000

/**
 * success: a confirmation, which closes itself. pending: done, but part of it is still
 * in progress and needs nobody (e.g. Google Calendar has not caught up); it closes itself
 * too. warning: something still needs a person (e.g. Google Calendar could not be
 * updated); it stays until dismissed.
 */
export type ToastTone = 'success' | 'pending' | 'warning'

/** Each tone has its own icon as well as its own colour, so colour is never the only difference. */
const TONE: Record<ToastTone, { icon: IconName; border: string; badge: string }> = {
  success: { icon: 'check', border: 'border-success/30', badge: 'bg-success-soft text-success' },
  pending: { icon: 'clock', border: 'border-line-strong', badge: 'bg-canvas-deep text-ink-secondary' },
  warning: { icon: 'info', border: 'border-warning/40', badge: 'bg-warning-soft text-warning' },
}

interface ToastProps {
  /** The message to show, or null when there is none. */
  message: string | null
  tone?: ToastTone
  /**
   * Give each new notice a new id where the same words can come twice in a row ("Room
   * saved." after two saves): the second is then shown, timed and announced as new.
   */
  id?: number
  onDismiss: () => void
}

/**
 * A confirmation such as "Booked: …", pinned to the bottom of the screen, so it
 * is seen wherever the page is scrolled to.
 *
 * The polite live region is always present and the message is placed inside it,
 * so screen readers announce it reliably: render the Toast always, with a null message
 * when there is nothing to say, never only while there is a message. A success closes
 * itself after a few seconds, but not while the pointer or keyboard focus is on it, and
 * can be closed at once. A warning is never green and never closes itself: it stays
 * until Dismiss.
 */
export function Toast({ message, tone = 'success', id, onDismiss }: ToastProps) {
  const [paused, setPaused] = useState(false)
  // The latest callback, so a parent re-rendering does not restart the timer.
  const dismiss = useRef(onDismiss)
  useEffect(() => {
    dismiss.current = onDismiss
  })
  useEffect(() => {
    if (!message || paused || tone === 'warning') return
    const timer = window.setTimeout(() => dismiss.current(), AUTO_DISMISS_MS)
    return () => window.clearTimeout(timer)
  }, [message, paused, tone, id])

  return (
    <div
      aria-live="polite"
      aria-atomic="true"
      // Above the bottom tab bar on smaller screens; bottom right beside the sidebar from 1024px.
      className="pointer-events-none fixed inset-x-4 bottom-20 z-40 flex justify-center sm:inset-x-auto sm:right-6 lg:bottom-6"
    >
      {message && (
        <div
          key={id}
          role="status"
          data-tone={tone}
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
          onFocus={() => setPaused(true)}
          onBlur={() => setPaused(false)}
          className={`pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border bg-surface p-3 pl-4 shadow-lg ${TONE[tone].border}`}
        >
          <span
            className={`mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full ${TONE[tone].badge}`}
          >
            <Icon name={TONE[tone].icon} size={14} />
          </span>
          <p className="min-w-0 flex-1 py-0.5 font-medium break-words">{message}</p>
          <Button variant="ghost" size="sm" onClick={onDismiss} className="-my-1.5">
            Dismiss
          </Button>
        </div>
      )}
    </div>
  )
}
