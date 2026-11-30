import { Navigate, Outlet, useLocation } from 'react-router'
import { useSession } from '../api/auth'
import { AppShell } from './AppShell'
import { SessionGate, SessionLoading } from './SessionGate'

/**
 * Everything inside requires a signed-in employee; others are sent to the login screen.
 *
 * While the session is being re-checked (the employee came back to the tab, see
 * auth/sessionCheck.ts), the pages are hidden behind the loading state: they may
 * belong to someone who is no longer signed in. They stay mounted, so if it is
 * still the same employee they reappear at once without reloading anything.
 * The shell is keyed by employee, so a different employee always gets freshly
 * mounted pages and never sees what the previous one had on screen.
 */
export function ProtectedLayout() {
  const location = useLocation()
  const session = useSession()
  const verifying = session.isFetching && !session.isPending

  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <>
            {verifying && <SessionLoading />}
            <div hidden={verifying} inert={verifying}>
              <AppShell key={employee.id} employee={employee}>
                <Outlet />
              </AppShell>
            </div>
          </>
        ) : (
          <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
        )
      }
    </SessionGate>
  )
}
