import type { ButtonHTMLAttributes } from 'react'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-outline'

const VARIANT: Record<Variant, string> = {
  // The one filled action per view.
  primary: 'bg-accent text-on-accent hover:bg-accent-strong active:bg-accent-pressed',
  // Everything else: outlined, so the primary action stays the obvious one.
  secondary:
    'border border-line-strong bg-surface text-ink hover:border-ink-secondary hover:bg-surface-sunken active:bg-canvas-deep',
  ghost: 'text-ink-secondary hover:bg-canvas-deep hover:text-ink active:bg-line',
  // Only for confirming a destructive action.
  danger: 'bg-danger text-on-accent hover:bg-danger-strong active:bg-danger-strong',
  // Starts a destructive action that is confirmed in a second step.
  'danger-outline':
    'border border-danger/40 bg-surface text-danger hover:bg-danger-soft active:bg-danger-soft',
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  /** md: 40px tall on phones (touch), 36px from 640px; the default. sm: 32px, for inline actions. */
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
  const sizing = size === 'sm' ? 'h-8 px-3 text-sm' : 'h-10 px-4 text-sm sm:h-9 sm:px-3.5'
  return (
    <button
      type={type}
      className={`inline-flex shrink-0 items-center justify-center gap-2 rounded-md font-semibold whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${sizing} ${VARIANT[variant]} ${className}`}
      {...rest}
    />
  )
}
