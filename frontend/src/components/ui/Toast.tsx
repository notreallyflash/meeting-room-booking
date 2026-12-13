import { useEffect, useRef, useState } from 'react'
import { Button } from './Button'
import { Icon } from './Icon'

const AUTO_DISMISS_MS = 8_000

/**
 * success: a confirmation, which closes itself. warning: something still needs the
 * employee (e.g. Google Calendar could not be updated); it stays until dismissed.
 */
export type ToastTone = 'success' | 'warning'

interface ToastProps {
  /** The message to show, or null when there is none. */
  message: string | null
  tone?: ToastTone
  onDismiss: () => void
}

/**
 * A confirmation such as "Booked: …", pinned to the bottom of the screen, so it
 * is seen wherever the page is scrolled to.
 *
 * The polite live region is always present and the message is placed inside it,
 * so screen readers announce it reliably. A success closes itself after a few seconds,
 * but not while the pointer or keyboard focus is on it, and can be closed at once.
 * A warning is never green and never closes itself: it stays until Dismiss.
 */
export function Toast({ message, tone = 'success', onDismiss }: ToastProps) {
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
  }, [message, paused, tone])

  return (
    <div
      aria-live="polite"
      aria-atomic="true"
      // Above the bottom tab bar on smaller screens; bottom right beside the sidebar from 1024px.
      className="pointer-events-none fixed inset-x-4 bottom-20 z-40 flex justify-center sm:inset-x-auto sm:right-6 lg:bottom-6"
    >
      {message && (
        <div
          role="status"
          data-tone={tone}
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
          onFocus={() => setPaused(true)}
          onBlur={() => setPaused(false)}
          className={`pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border bg-surface p-3 pl-4 shadow-lg ${
            tone === 'warning' ? 'border-warning/40' : 'border-success/30'
          }`}
        >
          <span
            className={`mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full ${
              tone === 'warning' ? 'bg-warning-soft text-warning' : 'bg-success-soft text-success'
            }`}
          >
            <Icon name={tone === 'warning' ? 'info' : 'check'} size={14} />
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
