/**
 * Remembers that the server ended the session (as opposed to the employee
 * logging out), so the login screen can explain why they are seeing it.
 * A plain flag: it only needs to survive until the login screen reads it.
 */
let expired = false

export function markSessionExpired(): void {
  expired = true
}

export function clearSessionExpired(): void {
  expired = false
}

export function wasSessionExpired(): boolean {
  return expired
}
