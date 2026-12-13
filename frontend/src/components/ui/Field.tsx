import {
  useId,
  useState,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'

// 16px text on small screens: mobile Safari zooms into any field smaller than that.
const CONTROL =
  'block w-full rounded-md border bg-surface px-3 text-base text-ink placeholder:text-muted hover:border-booked-edge disabled:bg-canvas disabled:text-muted sm:text-sm'

function borderFor(error?: string) {
  return error ? 'border-danger' : 'border-line-strong'
}

interface Common {
  label: string
  error?: string
  hint?: string
  /** Shown after the label, e.g. "optional". */
  note?: string
}

function Frame({
  id,
  label,
  note,
  error,
  hint,
  children,
}: Common & { id: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {label}
        {note && <span className="ml-1 font-normal text-muted">({note})</span>}
      </label>
      {children}
      {hint && !error && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="mt-1 text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  )
}

function describedBy(id: string, error?: string, hint?: string) {
  if (error) return `${id}-error`
  return hint ? `${id}-hint` : undefined
}

export function TextField({
  label,
  error,
  hint,
  note,
  className = '',
  ...rest
}: Common & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId()
  return (
    <Frame id={id} label={label} note={note} error={error} hint={hint}>
      <input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, error, hint)}
        className={`${CONTROL} h-11 sm:h-10 ${borderFor(error)} ${className}`}
        {...rest}
      />
    </Frame>
  )
}

export function TextAreaField({
  label,
  error,
  hint,
  note,
  className = '',
  ...rest
}: Common & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId()
  return (
    <Frame id={id} label={label} note={note} error={error} hint={hint}>
      <textarea
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, error, hint)}
        className={`${CONTROL} py-2 ${borderFor(error)} ${className}`}
        {...rest}
      />
    </Frame>
  )
}

export function SelectField({
  label,
  error,
  hint,
  note,
  className = '',
  children,
  ...rest
}: Common & SelectHTMLAttributes<HTMLSelectElement>) {
  const id = useId()
  return (
    <Frame id={id} label={label} note={note} error={error} hint={hint}>
      <select
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, error, hint)}
        className={`${CONTROL} h-11 sm:h-10 ${borderFor(error)} ${className}`}
        {...rest}
      >
        {children}
      </select>
    </Frame>
  )
}

/**
 * A password input with a Show/Hide toggle. The toggle is a real button after
 * the input (so Tab reaches it), says what it does to screen readers, and never
 * submits the form.
 */
export function PasswordField({
  label,
  error,
  hint,
  note,
  className = '',
  ...rest
}: Common & Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const id = useId()
  const [visible, setVisible] = useState(false)
  const name = label.toLowerCase()
  return (
    <Frame id={id} label={label} note={note} error={error} hint={hint}>
      <div className="relative">
        <input
          id={id}
          type={visible ? 'text' : 'password'}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, error, hint)}
          className={`${CONTROL} h-11 pr-16 sm:h-10 ${borderFor(error)} ${className}`}
          {...rest}
        />
        <button
          type="button"
          onClick={() => setVisible((shown) => !shown)}
          aria-controls={id}
          aria-label={visible ? `Hide ${name}` : `Show ${name}`}
          // Phones: the field's full 44px height and at least 44px wide (touch); from 640px
          // inset 2px inside the field's border, as before.
          className="absolute inset-y-0 right-0 min-w-11 rounded-r-md px-3 text-sm font-medium text-accent hover:bg-accent-soft sm:inset-y-0.5 sm:right-0.5 sm:min-w-0 sm:rounded"
        >
          {visible ? 'Hide' : 'Show'}
        </button>
      </div>
    </Frame>
  )
}
