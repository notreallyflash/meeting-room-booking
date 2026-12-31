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
  /** No answer arrived within REQUEST_TIMEOUT_MS. Whether the server acted on the request is unknown. */
  readonly timedOut: boolean

  constructor(
    status: number,
    kind: ApiErrorKind,
    message: string,
    retryAfterSeconds: number | null = null,
    timedOut = false,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.kind = kind
    this.retryAfterSeconds = retryAfterSeconds
    this.timedOut = timedOut
  }
}

/** Retry-After as whole seconds; the API only sends the seconds form, so a date is ignored. */
function retryAfterFrom(response: Response): number | null {
  const value = response.headers.get('Retry-After')?.trim()
  return value && /^\d+$/.test(value) ? Number(value) : null
}

const NETWORK_MESSAGE = 'Could not reach the server. Check your connection and try again.'
/**
 * How long a request may take before it is given up. Well above the server's own
 * worst case (it waits at most about 10 seconds for Google Calendar before answering).
 */
export const REQUEST_TIMEOUT_MS = 30_000
/**
 * A timed-out request that changes nothing (loading a schedule, signing in): asking again
 * is safe. Queries have already asked twice by the time this is shown (see retryRead).
 */
export const READ_TIMEOUT_MESSAGE = 'The server took too long to answer. Please try again.'
/**
 * A timed-out change (booking, cancelling, saving a room). It may have been saved even
 * though no answer arrived, so the message says so, and it is never sent again automatically.
 */
export const WRITE_TIMEOUT_MESSAGE =
  'The server took too long to answer. Your change may still have been saved: check before trying again.'
/**
 * A gateway answered instead of the API (502-504), or a success came back without
 * the API's JSON. On a host that sleeps when idle this usually means the server is
 * still starting, so the message says so rather than blaming the connection.
 */
export const STARTING_MESSAGE =
  'The server is starting up or briefly unavailable. Please wait a moment and try again.'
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
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  /** Set for calls where 401 is an expected answer (login, the session check). */
  skipUnauthorizedHandler?: boolean
  /**
   * Set for a POST that saves nothing a second attempt could duplicate (signing in), so
   * a timeout is worded as for a read. Every GET is treated this way already.
   */
  safeToRepeat?: boolean
  /** Let the request finish even if the page is being hidden or closed (small bodies only). */
  keepalive?: boolean
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = 'GET',
    body,
    skipUnauthorizedHandler = false,
    safeToRepeat = method === 'GET',
    keepalive = false,
  } = options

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
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      ...(keepalive ? { keepalive: true } : {}),
    })
  } catch (error) {
    // No response at all: offline, server down, DNS, or too slow. Not a reason to log anyone out.
    const timedOut = error instanceof DOMException && error.name === 'TimeoutError'
    if (!timedOut) throw new ApiError(0, 'network', NETWORK_MESSAGE)
    throw new ApiError(0, 'network', safeToRepeat ? READ_TIMEOUT_MESSAGE : WRITE_TIMEOUT_MESSAGE, null, true)
  }

  if (response.status === 204) return undefined as T

  let payload: unknown = null
  let isJson = false
  try {
    payload = await response.json()
    isJson = true
  } catch {
    // Non-JSON body, e.g. a proxy error page when the API is down.
  }

  if (!response.ok) {
    if (response.status === 401 && !skipUnauthorizedHandler) onUnauthorized?.()
    // 502-504 from the dev proxy or a gateway mean the API itself was not reached.
    if (response.status >= 502 && response.status <= 504) {
      throw new ApiError(response.status, 'network', STARTING_MESSAGE)
    }
    throw new ApiError(
      response.status,
      kindOf(response.status),
      messageFrom(payload, response.status),
      retryAfterFrom(response),
    )
  }
  // Every API answer with content is JSON. Anything else (a hosting platform's
  // holding page, say) is not data: treating it as data could, for example, make the
  // session check read "nobody signed in" and send the employee to the login page.
  if (!isJson) throw new ApiError(response.status, 'network', STARTING_MESSAGE)
  return payload as T
}

/** Automatic retries for a server that is still starting (never for other errors). */
export const STARTUP_RETRIES = 4
export const STARTUP_RETRY_DELAY_MS = 3_000
/** A read that timed out is asked once more, and only if it was the first failure. */
export const TIMEOUT_RETRIES = 1

/**
 * React Query `retry` option for queries (reads). Never give it to a mutation: a change
 * that got no answer may still have been saved, and sending it again could save it twice.
 *
 * Two cases are retried, both bounded:
 * - "the server is still starting" (a gateway error or a non-JSON success), a few times;
 * - a timeout, once. With the first attempt that is about a minute of waiting, which is
 *   what the slow-loading notice promises (lib/useSlowNotice.ts).
 *
 * A request that reached no server at all (offline) and every real API answer (401, 404,
 * 409, 422, 500 ...) are not retried, so those keep their immediate messages.
 */
export function retryRead(failureCount: number, error: unknown): boolean {
  if (!(error instanceof ApiError) || error.kind !== 'network') return false
  if (error.timedOut) return failureCount < TIMEOUT_RETRIES
  return error.status !== 0 && failureCount < STARTUP_RETRIES
}

/** React Query `retryDelay` to go with retryRead: a timeout has waited long enough already. */
export function retryReadDelay(_failureCount: number, error: unknown): number {
  return error instanceof ApiError && error.timedOut ? 0 : STARTUP_RETRY_DELAY_MS
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : SERVER_MESSAGE
}
