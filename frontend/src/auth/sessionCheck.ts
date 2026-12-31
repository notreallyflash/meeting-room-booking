import { focusManager, type QueryClient } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'
import { SESSION_KEY } from '../api/auth'
import type { Employee } from '../api/types'
import { markSessionExpired } from './sessionExpiry'
import { currentSessionMarker, rememberSessionMarker, sessionMayHaveChangedElsewhere } from './sessionMarker'

/**
 * Confirms who is signed in whenever the employee comes back to this tab or
 * window, before anything else is shown or refreshed.
 *
 * The session cookie is shared by every tab, so another tab may have signed in
 * someone else, or signed out, while this one was in the background. On return:
 *
 * 1. TanStack Query is told the window is not focused, so nothing that refreshes
 *    on focus (the schedule) can start yet.
 * 2. /auth/me is asked again, every time. While that is in flight the protected
 *    pages show the loading state instead of their data (see ProtectedLayout),
 *    unless it is certain that no tab of this browser has signed anyone in or out
 *    since the last confirmed check (auth/sessionMarker.ts). Then what is on screen
 *    still belongs to whoever the cookie belongs to, and it stays visible: an
 *    ordinary return to the tab does not blank the page.
 * 3. Only once /auth/me has answered is the window marked focused, so queries
 *    that refresh on focus run after the identity is known, never alongside it.
 *    A different employee clears the cache and remounts the pages (queryClient.ts,
 *    ProtectedLayout); no session (401) signs out as any other 401 would.
 * 4. If /auth/me could not be reached (network or server error), the window stays
 *    unfocused: nothing refreshes, and SessionGate shows its error with a Try
 *    again button instead of the pages. The first successful session check after
 *    that (normally the Try again button) marks the window focused again.
 *
 * Focus is only ever restored if this window is still the active one when the
 * check finishes: moving to another window while /auth/me is pending (including
 * during a Try again) is not undone by that request completing. A tab becoming
 * visible counts as arriving only if the window really has focus; a window that
 * is merely visible waits for a genuine focus event.
 *
 * Several focus events in a row share one check.
 */

type Outcome = 'confirmed' | 'failed'

// Whether the check in flight might find a different employee (or none): another tab
// signed someone in or out, or that cannot be ruled out. Module state, read by
// ProtectedLayout through useIdentityInDoubt; set only by verifySessionOnReturn.
let inDoubt = false
const doubtListeners = new Set<() => void>()

function setInDoubt(value: boolean): void {
  if (inDoubt === value) return
  inDoubt = value
  doubtListeners.forEach((listener) => listener())
}

function subscribeToDoubt(listener: () => void): () => void {
  doubtListeners.add(listener)
  return () => doubtListeners.delete(listener)
}

/** True while the pages must stay hidden during a session check (see step 2 above). */
export function useIdentityInDoubt(): boolean {
  return useSyncExternalStore(subscribeToDoubt, () => inDoubt)
}

/** Whether this browser window has focus (assumed so where the browser cannot say). */
function windowHasFocus(): boolean {
  return typeof document.hasFocus === 'function' ? document.hasFocus() : true
}

export function verifySessionOnReturn(queryClient: QueryClient): void {
  let checking: Promise<Outcome> | null = null
  let setFocused: ((focused?: boolean) => void) | null = null
  let awaitingRecovery = false
  // Whether this window is the one the employee is using. A window can be visible
  // (side by side with another) without being active, so this is tracked from
  // focus and blur, separately from document visibility.
  let windowActive = windowHasFocus()
  // The marker as the page loads, before its first /auth/me: that answer confirms it.
  rememberSessionMarker(currentSessionMarker())
  setInDoubt(false)

  /**
   * Focus refreshes may only resume in a window that is active and visible right
   * now. A check that finishes after the employee has moved to another window
   * confirms the identity but leaves this window unfocused; coming back starts a
   * new check.
   */
  function restoreFocusIfActive(): void {
    if (windowActive && document.visibilityState !== 'hidden') setFocused?.(true)
  }

  /** Never rejects: a failure is reported as 'failed'. */
  async function confirmIdentity(): Promise<Outcome> {
    if (!queryClient.getQueryData<Employee | null>(SESSION_KEY)) return 'confirmed' // nobody to protect
    try {
      await queryClient.refetchQueries({ queryKey: SESSION_KEY, exact: true }, { throwOnError: true })
    } catch {
      return 'failed'
    }
    if (queryClient.getQueryState(SESSION_KEY)?.status !== 'success') return 'failed'
    if (queryClient.getQueryData<Employee | null>(SESSION_KEY) === null) markSessionExpired()
    return 'confirmed'
  }

  function settle(outcome: Outcome): void {
    if (outcome === 'confirmed') {
      awaitingRecovery = false
      restoreFocusIfActive()
    } else {
      awaitingRecovery = true // stay unfocused until a session check succeeds
    }
  }

  // Recovery after a failed check: the next successful session fetch (normally the
  // Try again button in SessionGate) confirms the identity, so focus refreshes resume.
  queryClient.getQueryCache().subscribe((event) => {
    if (!awaitingRecovery || event.type !== 'updated' || event.action.type !== 'success') return
    if (event.query.queryKey[0] !== SESSION_KEY[0]) return
    awaitingRecovery = false
    if (event.query.state.data === null) markSessionExpired()
    restoreFocusIfActive()
  })

  focusManager.setEventListener((setFocusedByListener) => {
    setFocused = setFocusedByListener
    const leave = () => {
      windowActive = false
      setFocusedByListener(false)
    }
    /** The employee is now using this window: confirm who they are first. */
    const arrive = () => {
      windowActive = true
      setFocusedByListener(false) // hold focus refreshes until the identity is confirmed
      // Decided now, before anything is asked or rendered: hide the pages unless nothing
      // can have changed. A return during a check already in flight decides again.
      setInDoubt(sessionMayHaveChangedElsewhere())
      if (!checking) {
        const marker = currentSessionMarker() // read before /auth/me is asked
        checking = confirmIdentity()
          .then((outcome) => {
            if (outcome === 'confirmed') rememberSessionMarker(marker)
            return outcome
          })
          .finally(() => {
            checking = null
          })
      }
      void checking.then(settle)
    }
    const onVisibilityChange = () => {
      // Visible is not the same as in use: a window can be visible beside the one
      // that has focus. Only treat it as arrival if the window really has focus.
      if (document.visibilityState === 'hidden' || !windowHasFocus()) leave()
      else arrive()
    }

    window.addEventListener('focus', arrive)
    window.addEventListener('blur', leave)
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.removeEventListener('focus', arrive)
      window.removeEventListener('blur', leave)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  })
}
