import type { ReactNode } from 'react'
import { useSession } from '../api/auth'
import { errorMessage } from '../api/client'
import type { Employee } from '../api/types'
import { SLOW_NOTICE, useSlowNotice } from '../lib/useSlowNotice'
import { Alert } from './ui/Alert'
import { Button } from './ui/Button'

/**
 * Waits for the session check, then hands the result to its child.
 * If the check itself failed (server unreachable), it says so and offers a
 * retry instead of pretending the employee is logged out.
 */
/** Shown while it is not yet known who is signed in. */
export function SessionLoading() {
  const slow = useSlowNotice(true)
  return (
    <div role="status" className="mx-auto max-w-md p-8 text-center text-sm text-muted">
      <p>Loading…</p>
      {slow && <p className="mt-2">{SLOW_NOTICE}</p>}
    </div>
  )
}

export function SessionGate({ children }: { children: (employee: Employee | null) => ReactNode }) {
  const session = useSession()

  if (session.isPending) return <SessionLoading />


  if (session.isError) {
    return (
      <main className="mx-auto max-w-md p-8">
        <Alert
          tone="error"
          action={
            <Button size="sm" onClick={() => session.refetch()} disabled={session.isFetching}>
              Try again
            </Button>
          }
        >
          {errorMessage(session.error)}
        </Alert>
      </main>
    )
  }

  return <>{children(session.data)}</>
}
