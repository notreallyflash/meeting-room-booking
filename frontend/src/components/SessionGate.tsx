import type { ReactNode } from 'react'
import { useSession } from '../api/auth'
import { errorMessage } from '../api/client'
import type { Employee } from '../api/types'
import { Alert } from './ui/Alert'
import { Button } from './ui/Button'

/**
 * Waits for the session check, then hands the result to its child.
 * If the check itself failed (server unreachable), it says so and offers a
 * retry instead of pretending the employee is logged out.
 */
/** Shown while it is not yet known who is signed in. */
export function SessionLoading() {
  return (
    <p role="status" className="p-8 text-center text-sm text-muted">
      Loading…
    </p>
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
