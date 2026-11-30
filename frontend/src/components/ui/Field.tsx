import {
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'

const CONTROL =
  'block w-full rounded-md border bg-surface px-3 text-sm text-ink placeholder:text-muted disabled:bg-canvas disabled:text-muted'

function borderFor(error?: string) {
  return error ? 'border-danger' : 'border-line'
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
        className={`${CONTROL} h-10 ${borderFor(error)} ${className}`}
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
        className={`${CONTROL} h-10 ${borderFor(error)} ${className}`}
        {...rest}
      >
        {children}
      </select>
    </Frame>
  )
}
