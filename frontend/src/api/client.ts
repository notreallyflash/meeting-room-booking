/**
 * The one place that talks to the backend. Every API module goes through
 * apiRequest, so errors and expired sessions are handled the same way everywhere.
 *
 * Authentication is an HttpOnly session cookie set by the server. The browser
 * attaches it by itself (credentials: 'include'); this code never sees, reads
 * or stores the token.
 */

const API_BASE = '/api/v1'

export type ApiErrorKind = 'network' | 'unauthorized' | 'conflict' | 'not_found' | 'invalid' | 'server'

export class ApiError extends Error {
  readonly status: number
  readonly kind: ApiErrorKind
  /** Seconds from the server's Retry-After header (429 and 503), or null without one. */
  readonly retryAfterSeconds: number | null

  constructor(status: number, kind: ApiErrorKind, message: string, retryAfterSeconds: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.kind = kind
    this.retryAfterSeconds = retryAfterSeconds
  }
}

/** Retry-After as whole seconds; the API only sends the seconds form, so a date is ignored. */
function retryAfterFrom(response: Response): number | null {
  const value = response.headers.get('Retry-After')?.trim()
  return value && /^\d+$/.test(value) ? Number(value) : null
}

const NETWORK_MESSAGE = 'Could not reach the server. Check your connection and try again.'
const SERVER_MESSAGE = 'Something went wrong on the server. Please try again.'

function kindOf(status: number): ApiErrorKind {
  if (status === 401) return 'unauthorized'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 400 || status === 422) return 'invalid'
  return 'server'
}

/** FastAPI sends {"detail": "text"} for our own errors and a list for field validation. */
function messageFrom(body: unknown, status: number): string {
  if (status >= 500) return SERVER_MESSAGE // never show internal error text
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item as { msg?: unknown }).msg)
      .filter((msg): msg is string => typeof msg === 'string')
    if (messages.length > 0) return messages.join(' ')
  }
  return 'Something went wrong. Please try again.'
}

type UnauthorizedHandler = () => void
let onUnauthorized: UnauthorizedHandler | null = null

/** Called once at start-up; runs whenever the server says the session is no longer valid. */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  onUnauthorized = handler
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'DELETE'
  body?: unknown
  /** Set for calls where 401 is an expected answer (login, the session check). */
  skipUnauthorizedHandler?: boolean
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, skipUnauthorizedHandler = false } = options

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    // No response at all: offline, server down, DNS. Not a reason to log anyone out.
    throw new ApiError(0, 'network', NETWORK_MESSAGE)
  }

  if (response.status === 204) return undefined as T

  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    // Non-JSON body, e.g. a proxy error page when the API is down.
  }

  if (!response.ok) {
    if (response.status === 401 && !skipUnauthorizedHandler) onUnauthorized?.()
    // 502-504 from the dev proxy or a gateway mean the API itself was not reached.
    if (response.status >= 502 && response.status <= 504) {
      throw new ApiError(response.status, 'network', NETWORK_MESSAGE)
    }
    throw new ApiError(
      response.status,
      kindOf(response.status),
      messageFrom(payload, response.status),
      retryAfterFrom(response),
    )
  }
  return payload as T
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : SERVER_MESSAGE
}
