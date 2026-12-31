import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { ITEM_TEXT_MAX_LENGTH } from '../../api/meetings'
import { Button } from '../ui/Button'
import { Icon, type IconName } from '../ui/Icon'

export const INPUT =
  'block h-11 w-full rounded-md border border-line-strong bg-surface px-3 text-base text-ink placeholder:text-muted hover:border-booked-edge disabled:bg-canvas disabled:text-muted sm:h-10 sm:text-sm'

/** A square icon button: 44px on phones, 32px from 640px. Its name is the label. */
export function IconButton({
  icon,
  label,
  onClick,
  disabled = false,
}: {
  icon: IconName
  label: string
  onClick: () => void
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="inline-flex size-11 shrink-0 items-center justify-center rounded-md text-ink-secondary hover:bg-canvas-deep hover:text-ink disabled:cursor-not-allowed disabled:opacity-35 sm:size-8"
    >
      <Icon name={icon} />
    </button>
  )
}

/**
 * Delete in two steps, in place: the first press asks, the second deletes. Moving
 * focus away or pressing Escape withdraws the question.
 */
export function DeleteControl({ what, onDelete, busy }: { what: string; onDelete: () => void; busy: boolean }) {
  const [asking, setAsking] = useState(false)
  if (!asking) return <IconButton icon="close" label={`Delete: ${what}`} onClick={() => setAsking(true)} />
  return (
    <span
      className="flex shrink-0 items-center gap-1"
      onKeyDown={(event) => event.key === 'Escape' && setAsking(false)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setAsking(false)
      }}
    >
      <Button size="sm" variant="danger" autoFocus disabled={busy} onClick={onDelete} aria-label={`Delete: ${what}`}>
        Delete
      </Button>
      <Button size="sm" onClick={() => setAsking(false)}>
        Keep
      </Button>
    </span>
  )
}

/**
 * An item's text, edited in place: press it to edit, Enter to save, Escape to give up.
 * `onKeyDown` lets a list add its own keys (the agenda's Alt+arrows).
 */
export function EditableText({
  text,
  label,
  struck = false,
  readOnly = false,
  onSave,
  onKeyDown,
  focusRef,
}: {
  text: string
  label: string
  struck?: boolean
  readOnly?: boolean
  onSave: (text: string) => void
  onKeyDown?: (event: KeyboardEvent<HTMLButtonElement>) => void
  focusRef?: (element: HTMLButtonElement | null) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const style = `min-w-0 flex-1 py-2.5 text-left break-words sm:py-1.5 ${struck ? 'text-muted line-through' : 'text-ink'}`
  if (readOnly) return <span className={style}>{text}</span>
  if (draft === null) {
    return (
      <button
        type="button"
        ref={focusRef}
        aria-label={`Edit: ${text}`}
        onClick={() => setDraft(text)}
        onKeyDown={onKeyDown}
        className={`${style} -mx-1 min-h-11 rounded px-1 hover:bg-surface-sunken sm:min-h-0`}
      >
        {text}
      </button>
    )
  }
  const finish = () => {
    const value = draft.trim()
    if (value && value !== text) onSave(value)
    setDraft(null)
  }
  return (
    <input
      autoFocus
      aria-label={label}
      value={draft}
      maxLength={ITEM_TEXT_MAX_LENGTH}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={finish}
      onKeyDown={(event) => {
        if (event.key === 'Enter') finish()
        if (event.key === 'Escape') setDraft(null)
      }}
      className={`${INPUT} flex-1`}
    />
  )
}

export interface PendingItem {
  id: string
  text: string
  failed: string | null
}

/** New items the server has not confirmed yet. One that failed keeps its text and offers another try. */
export function PendingRows({
  pending,
  onRetry,
  onRemove,
}: {
  pending: PendingItem[]
  onRetry: (item: PendingItem) => void
  onRemove: (item: PendingItem) => void
}) {
  return (
    <>
      {pending.map((item) => (
        <li key={item.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
          <span className="min-w-0 flex-1 break-words text-ink-secondary">{item.text}</span>
          {item.failed === null ? (
            <span className="text-xs text-muted">Saving…</span>
          ) : (
            <span role="alert" className="flex flex-wrap items-center gap-2 text-xs font-medium text-danger">
              Not saved. {item.failed}
              <Button size="sm" onClick={() => onRetry(item)}>
                Try again
              </Button>
              <Button size="sm" variant="ghost" onClick={() => onRemove(item)}>
                Remove
              </Button>
            </span>
          )}
        </li>
      ))}
    </>
  )
}

/** The one-line field at the end of a list: Enter adds, and the cursor stays for the next. */
export function AddLine({
  label,
  placeholder,
  onAdd,
  autoFocus = false,
}: {
  label: string
  placeholder: string
  onAdd: (text: string) => void
  autoFocus?: boolean
}) {
  const [value, setValue] = useState('')
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (autoFocus) input.current?.focus()
  }, [autoFocus])
  const add = () => {
    const text = value.trim()
    if (!text) return
    onAdd(text)
    setValue('')
    input.current?.focus()
  }
  return (
    <div className="mt-3 flex gap-2">
      <input
        ref={input}
        aria-label={label}
        placeholder={placeholder}
        value={value}
        maxLength={ITEM_TEXT_MAX_LENGTH}
        enterKeyHint="done"
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault()
            add()
          }
        }}
        className={INPUT}
      />
      {/* For touch keyboards without an obvious Enter, and for anyone who prefers a button. */}
      <Button onClick={add} disabled={!value.trim()} aria-label={`${label}: add`}>
        Add
      </Button>
    </div>
  )
}

export function SectionPanel({
  id,
  title,
  aside,
  children,
}: {
  id: string
  title: string
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <section aria-labelledby={id} className="overflow-hidden rounded-xl border border-line bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-5 py-3.5">
        <h2 id={id} className="text-sm font-semibold text-ink">
          {title}
        </h2>
        {aside}
      </div>
      <div className="px-5 pt-2 pb-4">{children}</div>
    </section>
  )
}
