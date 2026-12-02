import type { ButtonHTMLAttributes } from 'react'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-outline'

const VARIANT: Record<Variant, string> = {
  // The one filled action per view.
  primary: 'bg-accent text-on-accent hover:bg-accent-strong active:bg-accent-strong',
  // Everything else: outlined, so the primary action stays the obvious one.
  secondary: 'border border-line-strong bg-surface text-ink hover:bg-canvas active:bg-booked',
  ghost: 'text-ink-secondary hover:bg-booked hover:text-ink active:bg-line',
  // Only for confirming a destructive action.
  danger: 'bg-danger text-on-accent hover:bg-danger-strong active:bg-danger-strong',
  // Starts a destructive action that is confirmed in a second step.
  'danger-outline':
    'border border-danger/40 bg-surface text-danger hover:bg-danger-soft active:bg-danger-soft',
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  /** md: 40px tall, the default; sm: 32px, for toolbars and inline actions. */
  size?: 'sm' | 'md'
}

/** Icons go inside as children (see ui/Icon); the label text stays the accessible name. */
export function Button({
  variant = 'secondary',
  size = 'md',
  type = 'button',
  className = '',
  ...rest
}: ButtonProps) {
  const sizing = size === 'sm' ? 'h-8 px-3 text-sm' : 'h-10 px-4 text-sm'
  return (
    <button
      type={type}
      className={`inline-flex shrink-0 items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${sizing} ${VARIANT[variant]} ${className}`}
      {...rest}
    />
  )
}
