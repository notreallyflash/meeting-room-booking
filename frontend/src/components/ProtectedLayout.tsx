import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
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
 * still the same employee they reappear at once without reloading anything, at the
 * scroll position the employee left them (see useScrollKeptWhileHidden).
 * The shell is keyed by employee, so a different employee always gets freshly
 * mounted pages and never sees what the previous one had on screen.
 */
export function ProtectedLayout() {
  const location = useLocation()
  const session = useSession()
  const verifying = session.isFetching && !session.isPending
  const pages = useRef<HTMLDivElement>(null)
  useScrollKeptWhileHidden(verifying, session.data?.id ?? null, pages)

  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <>
            {verifying && <SessionLoading />}
            <div ref={pages} hidden={verifying} inert={verifying}>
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

/**
 * Hiding the pages shrinks the document, and the browser resets the window's scroll
 * to the top. The last position the employee scrolled to (recorded while the pages
 * are shown) is put back the moment they are shown again, before the browser paints,
 * and only if they are the same mounted pages of the same employee: a different
 * employee, an expired session or a failed check never get it.
 */
function useScrollKeptWhileHidden(hidden: boolean, employeeId: string | null, pages: RefObject<HTMLDivElement | null>) {
  const saved = useRef({ x: 0, y: 0 })
  const isHidden = useRef(false)
  const hiddenFor = useRef<{ employeeId: string | null; element: HTMLDivElement | null } | null>(null)

  useEffect(() => {
    const record = () => {
      if (!isHidden.current) saved.current = { x: window.scrollX, y: window.scrollY }
    }
    record()
    window.addEventListener('scroll', record, { passive: true })
    return () => window.removeEventListener('scroll', record)
  }, [])

  useLayoutEffect(() => {
    isHidden.current = hidden
    if (hidden) {
      // The scroll the browser makes after hiding (to the top) is not the employee's: not recorded.
      hiddenFor.current = { employeeId, element: pages.current }
      return
    }
    const before = hiddenFor.current
    hiddenFor.current = null
    if (!before || !employeeId || before.employeeId !== employeeId) return
    if (!pages.current || pages.current !== before.element || !pages.current.isConnected) return
    const { x, y } = saved.current
    if (window.scrollX !== x || window.scrollY !== y) window.scrollTo({ left: x, top: y, behavior: 'instant' })
  }, [hidden, employeeId, pages])
}
