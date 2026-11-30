import { useEffect, useId, useRef, type ReactNode } from 'react'

interface DialogProps {
  title: string
  onClose: () => void
  children: ReactNode
}

/**
 * A modal built on the native <dialog>, which keeps keyboard focus inside,
 * makes the rest of the page inert and returns focus to the opener on close.
 * Render it only while it should be open; it opens itself when mounted.
 */
export function Dialog({ title, onClose, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (!dialog.open) dialog.showModal()
    return () => {
      if (dialog.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      // Escape: let the parent decide, so it can unmount us.
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      // A click on the dimmed backdrop lands on the dialog element itself.
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
      className="m-auto w-[calc(100vw-2rem)] max-w-md rounded-lg border border-line bg-surface p-0 text-ink shadow-lg"
    >
      <div className="p-5 sm:p-6">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={titleId} className="min-w-0 text-lg font-semibold break-words">
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="-mt-1 -mr-2 rounded-md px-2 py-1 text-xl leading-none text-muted hover:bg-booked hover:text-ink"
          >
            ×
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}
