import { useSyncExternalStore } from 'react'

/**
 * Whether a CSS media query matches, kept up to date. Used where a layout is a
 * different component tree rather than a restyle (the phone agenda instead of the
 * room calendar), so only one of them is rendered and fetched for.
 * Without matchMedia (some test environments) it reports false: the wide layout.
 */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof window.matchMedia !== 'function') return () => {}
      const list = window.matchMedia(query)
      list.addEventListener('change', onChange)
      return () => list.removeEventListener('change', onChange)
    },
    () => typeof window.matchMedia === 'function' && window.matchMedia(query).matches,
    () => false,
  )
}

/** Whether the employee asked for reduced motion: scrolling then jumps instead of gliding. */
export function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** Below 640px: the phone layout (room picker and agenda). */
export const PHONE_QUERY = '(max-width: 639px)'
