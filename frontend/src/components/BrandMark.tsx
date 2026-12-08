/**
 * Atrium's Shared Table mark (option A, approved): a long table with two seats
 * on each side, on a 32-unit grid. The same geometry is used by public/favicon.svg.
 *
 * It takes the colour of the text around it (currentColor), so one component
 * gives the terracotta, ink and reversed (linen) versions. Decorative wherever it
 * sits beside the product name, so it is hidden from assistive technology.
 */
export function BrandMark({ size = 26, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 32 32"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      fill="currentColor"
      className={`shrink-0 ${className}`}
    >
      <rect x="3" y="11" width="26" height="10" rx="3" />
      <rect x="7" y="3.5" width="6.5" height="4.5" rx="2.25" />
      <rect x="18.5" y="3.5" width="6.5" height="4.5" rx="2.25" />
      <rect x="7" y="24" width="6.5" height="4.5" rx="2.25" />
      <rect x="18.5" y="24" width="6.5" height="4.5" rx="2.25" />
    </svg>
  )
}

/** The lowercase "atrium" wordmark (DM Sans 600, tight tracking). */
export function Wordmark({ className = '' }: { className?: string }) {
  return <span className={`font-semibold tracking-[-0.035em] ${className}`}>atrium</span>
}

/**
 * Mark and wordmark together. `tone`:
 * - 'default': terracotta mark, ink wordmark (on white or linen);
 * - 'reversed': linen mark and wordmark (on terracotta or dark ink).
 * `size` is the mark's size; the wordmark scales with it (26px mark, 21px wordmark in the app bar).
 */
export function Brand({ tone = 'default', size = 26 }: { tone?: 'default' | 'reversed'; size?: number }) {
  return (
    <span
      className={`inline-flex items-center gap-[0.43em] ${tone === 'reversed' ? 'text-canvas' : 'text-ink'}`}
      style={{ fontSize: `${Math.round(size * 0.81)}px` }}
    >
      <span className={tone === 'reversed' ? '' : 'text-accent'}>
        <BrandMark size={size} />
      </span>
      <Wordmark className="leading-none" />
    </span>
  )
}
