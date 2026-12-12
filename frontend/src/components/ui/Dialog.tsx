import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import { Icon } from './Icon'

interface DialogProps {
  title: string
  onClose: () => void
  children: ReactNode
  /** md: 448px, for details and confirmations; lg: 512px, for forms. */
  size?: 'md' | 'lg'
  /**
   * The parent will not close the dialog for now (a booking is being saved, say). The corner
   * button is disabled, Escape and the backdrop do nothing, and if the browser closes the
   * dialog anyway, it is opened again. Off by default.
   */
  closeDisabled?: boolean
}

/**
 * Shows a dialog as a modal. showModal() focuses the first focusable element (the close
 * button), which overrides React's autoFocus: focus goes where the dialog asks instead.
 */
function open(dialog: HTMLDialogElement) {
  if (!dialog.open) dialog.showModal()
  dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus()
}

/**
 * A modal built on the native <dialog>, which keeps keyboard focus inside,
 * makes the rest of the page inert and returns focus to the opener on close.
 * Render it only while it should be open; it opens itself when mounted.
 * Mark the field that should receive focus on opening with `data-autofocus`.
 */
export function Dialog({ title, onClose, children, size = 'md', closeDisabled = false }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  /** True while mounted. A close event after unmounting (our own, or a close the parent accepted) is left alone. */
  const mounted = useRef(false)
  /** The browser is closing the dialog although closing was refused: open it again once it has. */
  const reopen = useRef(false)

  // A layout effect, so the cleanup closes the dialog while it is still in the page:
  // only then does the browser return focus to the element that opened it. (A passive
  // effect's cleanup runs after React has removed the dialog, leaving focus on <body>.)
  useLayoutEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    mounted.current = true
    open(dialog)
    return () => {
      mounted.current = false
      if (dialog.open) dialog.close()
    }
  }, [])

  /** A close the user asks for (corner button, Escape, backdrop): the parent decides, unless it has refused. */
  function requestClose() {
    if (!closeDisabled) onClose()
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      // Escape: let the parent decide, so it can unmount us. A browser may refuse to let a
      // repeated Escape be prevented (the cancel event is then not cancelable) and close the
      // dialog itself; if closing is refused, that is noted here and undone on 'close'.
      onCancel={(event) => {
        event.preventDefault()
        if (!event.cancelable && closeDisabled) reopen.current = true
        requestClose()
      }}
      // The native close event, a separate task after the element has closed. By then a parent
      // that accepted the close has unmounted us; one that refused still shows us: reopen.
      onClose={(event) => {
        const dialog = event.currentTarget
        const refused = reopen.current || closeDisabled
        reopen.current = false
        if (refused && mounted.current && dialog.isConnected && !dialog.open) open(dialog)
      }}
      // A click on the dimmed backdrop lands on the dialog element itself.
      onClick={(event) => {
        if (event.target === event.currentTarget) requestClose()
      }}
      // Never taller than the screen: on a small phone the content scrolls inside.
      className={`m-auto max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain rounded-xl border border-line bg-surface p-0 text-ink shadow-lg ${
        size === 'lg' ? 'max-w-lg' : 'max-w-md'
      }`}
    >
      <div className="p-5 sm:p-6">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={titleId} className="min-w-0 pt-1 text-lg font-semibold break-words">
            {title}
          </h2>
          <button
            type="button"
            onClick={requestClose}
            disabled={closeDisabled}
            aria-label="Close dialog"
            // 44x44 at every width. The negative margins keep the icon exactly where it was
            // and the header no taller (40px tall on phones, 32px from 640px), so only the
            // touch area grows, into the dialog's padding. Disabled: dimmed, as Button is.
            className="-my-0.5 -mr-2.5 inline-flex size-11 shrink-0 items-center justify-center rounded-md text-muted hover:bg-canvas-deep hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent disabled:hover:text-muted sm:-my-1.5 sm:-mr-3.5"
          >
            <Icon name="close" size={18} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}
