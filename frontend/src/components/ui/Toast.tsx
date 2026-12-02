import { useEffect, useRef, useState } from 'react'
import { Button } from './Button'
import { Icon } from './Icon'

const AUTO_DISMISS_MS = 8_000

interface ToastProps {
  /** The message to show, or null when there is none. */
  message: string | null
  onDismiss: () => void
}

/**
 * A confirmation such as "Booked: …", pinned to the bottom of the screen, so it
 * is seen wherever the page is scrolled to.
 *
 * The polite live region is always present and the message is placed inside it,
 * so screen readers announce it reliably. It closes itself after a few seconds,
 * but not while the pointer or keyboard focus is on it, and can be closed at once.
 */
export function Toast({ message, onDismiss }: ToastProps) {
  const [paused, setPaused] = useState(false)
  // The latest callback, so a parent re-rendering does not restart the timer.
  const dismiss = useRef(onDismiss)
  useEffect(() => {
    dismiss.current = onDismiss
  })
  useEffect(() => {
    if (!message || paused) return
    const timer = window.setTimeout(() => dismiss.current(), AUTO_DISMISS_MS)
    return () => window.clearTimeout(timer)
  }, [message, paused])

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
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
          onFocus={() => setPaused(true)}
          onBlur={() => setPaused(false)}
          className="pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border border-success/30 bg-surface p-3 pl-4 shadow-lg"
        >
          <span className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full bg-success-soft text-success">
            <Icon name="check" size={14} />
          </span>
          <p className="min-w-0 flex-1 py-0.5 font-medium break-words">{message}</p>
          <Button variant="ghost" size="sm" onClick={onDismiss} className="-my-1.5 max-sm:h-10">
            Dismiss
          </Button>
        </div>
      )}
    </div>
  )
}
