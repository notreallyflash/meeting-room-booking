import { useEffect, useState } from 'react'

/** How long loading may take before the "server is waking up" explanation appears. */
export const SLOW_NOTICE_MS = 4_000

/**
 * Shown under a loading message that has taken longer than usual. "Up to a minute" is
 * what a read really gets: one attempt of REQUEST_TIMEOUT_MS and one retry (api/client.ts).
 */
export const SLOW_NOTICE =
  'The server is waking up after a quiet period. This can take up to a minute; there is no need to reload.'

/**
 * True once `active` (something is loading) has lasted SLOW_NOTICE_MS.
 *
 * The hosted service sleeps when nobody has used it for a while, and the first
 * request then takes much longer than usual. Saying so after a few seconds is
 * better than an unexplained spinner, and much better than an error.
 */
export function useSlowNotice(active: boolean, delayMs = SLOW_NOTICE_MS): boolean {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    if (!active) {
      setSlow(false)
      return
    }
    const timer = setTimeout(() => setSlow(true), delayMs)
    return () => clearTimeout(timer)
  }, [active, delayMs])
  return active && slow
}
