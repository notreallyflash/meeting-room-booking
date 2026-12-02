/**
 * The product mark: four time slots, one of them taken. Decorative wherever it
 * appears next to the product name, so it is hidden from assistive technology.
 */
export function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 32 32"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <rect width="32" height="32" rx="8" className="fill-accent" />
      <g fill="none" stroke="#ffffff" strokeWidth="2">
        <rect x="8" y="8" width="7" height="7" rx="1.5" />
        <rect x="17" y="8" width="7" height="7" rx="1.5" />
        <rect x="8" y="17" width="7" height="7" rx="1.5" />
      </g>
      <rect x="17" y="17" width="7" height="7" rx="1.5" fill="#ffffff" />
    </svg>
  )
}

/** Mark and product name together, as used in the navigation and on the sign-in screens. */
export function Brand({ tone = 'dark' }: { tone?: 'dark' | 'light' }) {
  return (
    <span className="flex items-center gap-3">
      <BrandMark />
      <span className={`text-sm font-semibold ${tone === 'dark' ? 'text-white' : 'text-ink'}`}>
        Meeting Room Booking
      </span>
    </span>
  )
}
