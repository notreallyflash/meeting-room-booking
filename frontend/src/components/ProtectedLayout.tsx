import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'
import { useSession } from '../api/auth'
import { useIdentityInDoubt } from '../auth/sessionCheck'
import { AppShell } from './AppShell'
import { SessionGate, SessionLoading } from './SessionGate'

/**
 * Everything inside requires a signed-in employee; others are sent to the login screen.
 *
 * The session is re-checked every time the employee comes back to the tab (see
 * auth/sessionCheck.ts). What happens to the pages meanwhile depends on whether
 * someone else could now be signed in:
 *
 * - Nobody has signed in or out in any tab of this browser since the last check
 *   (the usual case): the pages stay as they are, visible and usable, with focus
 *   and scroll untouched. The check still runs; a session that has ended still
 *   signs out, and a failed check still replaces the pages with its error.
 * - Otherwise, or when that cannot be known: the pages are hidden behind the
 *   loading state, because they may belong to someone who is no longer signed in.
 *   They stay mounted, so if it is still the same employee they reappear at once
 *   without reloading anything, at the scroll position the employee left them
 *   (see useScrollKeptWhileHidden).
 *
 * The shell is keyed by employee, so a different employee always gets freshly
 * mounted pages and never sees what the previous one had on screen.
 */
export function ProtectedLayout() {
  const location = useLocation()
  const session = useSession()
  const inDoubt = useIdentityInDoubt()
  const concealed = inDoubt && session.isFetching && !session.isPending
  const pages = useRef<HTMLDivElement>(null)
  useScrollKeptWhileHidden(concealed, session.data?.id ?? null, pages)

  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <>
            {concealed && <SessionLoading />}
            <div ref={pages} hidden={concealed} inert={concealed}>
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
