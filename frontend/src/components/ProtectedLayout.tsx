import { Navigate, Outlet, useLocation } from 'react-router'
import { AppShell } from './AppShell'
import { SessionGate } from './SessionGate'

/** Everything inside requires a signed-in employee; others are sent to the login screen. */
export function ProtectedLayout() {
  const location = useLocation()

  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <AppShell employee={employee}>
            <Outlet />
          </AppShell>
        ) : (
          <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
        )
      }
    </SessionGate>
  )
}
