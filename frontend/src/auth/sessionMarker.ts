/**
 * Lets a tab tell, the instant the employee comes back to it, whether another tab of
 * this browser has signed anyone in or out since this tab last confirmed who is signed in.
 *
 * The session cookie is HttpOnly and shared by every tab, so a tab cannot see it change.
 * Instead, every sign-in and sign-out writes a new random marker to localStorage, which
 * is shared by exactly the same tabs as the cookie (same site, same browser profile) and
 * can be read synchronously. A tab remembers the marker that went with its last confirmed
 * identity. On return:
 *
 * - marker unchanged: nobody signed in or out through Atrium in this browser, so what is
 *   on screen still belongs to the person the cookie belongs to. The pages may stay
 *   visible while /auth/me is asked again (auth/sessionCheck.ts).
 * - marker changed, missing, or storage not usable: unknown. The pages are hidden until
 *   /auth/me has answered, exactly as before this existed.
 *
 * The marker is a random value and nothing else: no token, no employee, no time of use.
 * It grants nothing and is never sent to the server. It only ever decides whether a
 * loading state is shown; the identity check itself always runs.
 */
export const SESSION_MARKER_KEY = 'atrium.session-marker'

/** The marker that went with this tab's last confirmed identity. undefined: storage cannot be relied on. */
let known: string | undefined

/** null: no marker yet. undefined: storage cannot be read. */
function read(): string | null | undefined {
  try {
    return window.localStorage.getItem(SESSION_MARKER_KEY)
  } catch {
    return undefined
  }
}

/** Writes a new marker and returns it; undefined if it could not be stored and read back. */
function write(): string | undefined {
  try {
    const marker = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
    window.localStorage.setItem(SESSION_MARKER_KEY, marker)
    return window.localStorage.getItem(SESSION_MARKER_KEY) === marker ? marker : undefined
  } catch {
    return undefined
  }
}

/** The marker in force now, created if there is none. Read it before asking /auth/me. */
export function currentSessionMarker(): string | undefined {
  return read() ?? write()
}

/**
 * The identity has been confirmed by a request sent after `marker` was read. (Only such
 * a marker: one read after the answer could hide a sign-in the answer did not see.)
 */
export function rememberSessionMarker(marker: string | undefined): void {
  known = marker
}

/** This tab is signing someone in or out: every other tab must check before showing its pages. */
export function announceSessionChange(): void {
  known = write()
}

/** False only when it is certain that no tab has signed anyone in or out since the last confirmed check. */
export function sessionMayHaveChangedElsewhere(): boolean {
  return known === undefined || read() !== known
}
