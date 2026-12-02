import { useEffect, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router'
import { useLogout } from '../api/auth'
import type { Employee } from '../api/types'
import { clearSessionExpired } from '../auth/sessionExpiry'
import { initials } from '../lib/initials'
import { Brand, BrandMark } from './BrandMark'
import { Icon, type IconName } from './ui/Icon'

const PRODUCT_NAME = 'Meeting Room Booking'

const NAV: { to: string; label: string; end: boolean; icon: IconName }[] = [
  { to: '/', label: 'Room Schedule', end: true, icon: 'timeline' },
  { to: '/bookings', label: 'My Bookings', end: false, icon: 'list' },
]

/** "Room Schedule · Meeting Room Booking" in the browser tab, back to the plain name on leaving. */
function usePageTitle(pathname: string) {
  const page = NAV.find((item) => (item.end ? pathname === item.to : pathname.startsWith(item.to)))
  useEffect(() => {
    document.title = page ? `${page.label} · ${PRODUCT_NAME}` : PRODUCT_NAME
    return () => {
      document.title = PRODUCT_NAME
    }
  }, [page])
}

/**
 * The product frame. One header and one navigation, laid out per screen size:
 * - from 1024px, a navy sidebar: brand, navigation, and the signed-in employee at the foot;
 * - below that, a navy top bar (brand, employee, sign out) and the same navigation as a
 *   bottom tab bar within thumb reach.
 */
export function AppShell({ employee, children }: { employee: Employee; children: ReactNode }) {
  const logout = useLogout()
  const { pathname } = useLocation()
  usePageTitle(pathname)

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>

      <header className="on-navy sticky top-0 z-30 flex h-14 items-center gap-3 bg-nav px-4 text-nav-text sm:px-6 lg:h-screen lg:flex-col lg:items-stretch lg:gap-0 lg:px-3 lg:py-5">
        <Link to="/" className="rounded-lg lg:px-2" aria-label={`${PRODUCT_NAME}, room schedule`}>
          <span className="lg:hidden">
            <BrandMark size={30} />
          </span>
          <span className="hidden lg:block">
            <Brand />
          </span>
        </Link>

        <nav
          aria-label="Main"
          className="nav-bar fixed inset-x-0 bottom-0 z-30 flex border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] lg:static lg:mt-8 lg:flex-col lg:gap-1 lg:border-0 lg:bg-transparent lg:pb-0"
        >
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `relative flex flex-1 flex-col items-center justify-center gap-1 py-2 text-xs font-medium lg:flex-none lg:flex-row lg:justify-start lg:gap-3 lg:rounded-lg lg:px-3 lg:py-2.5 lg:text-sm ${
                  isActive
                    ? 'text-accent lg:bg-nav-active lg:text-white'
                    : 'text-muted hover:text-ink lg:text-nav-text lg:hover:bg-nav-raised lg:hover:text-white'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  {/* Active marker: a bar on the left in the sidebar, on top in the tab bar. */}
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-6 top-0 h-0.5 rounded-full bg-accent lg:inset-x-auto lg:top-2 lg:bottom-2 lg:left-0 lg:h-auto lg:w-1 lg:bg-nav-accent"
                    />
                  )}
                  <Icon name={item.icon} size={20} className="lg:size-[18px]" />
                  {item.label}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="ml-auto flex min-w-0 items-center gap-2 lg:mt-auto lg:ml-0 lg:gap-3 lg:border-t lg:border-nav-line lg:px-2 lg:pt-4">
          <span
            aria-hidden="true"
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-nav-active text-xs font-semibold text-white ring-1 ring-nav-line lg:size-9"
          >
            {initials(employee.full_name)}
          </span>
          {/* Narrow screens show only the initials; the name stays available to screen readers. */}
          <span className="min-w-0 flex-1 max-sm:sr-only">
            <span className="block truncate text-sm font-medium text-white" title={employee.full_name}>
              <span className="sr-only">Signed in as </span>
              {employee.full_name}
            </span>
            <span className="block truncate text-xs text-nav-muted" title={employee.email}>
              {employee.email}
            </span>
          </span>
          <button
            type="button"
            disabled={logout.isPending}
            onClick={() => {
              clearSessionExpired()
              logout.mutate()
            }}
            aria-label="Log out"
            title="Log out"
            className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg text-nav-text hover:bg-nav-raised hover:text-white disabled:opacity-50"
          >
            <Icon name="log-out" size={18} />
          </button>
        </div>
      </header>

      {/* Bottom padding below 1024px keeps content clear of the tab bar. */}
      <main id="main" className="min-w-0 px-4 pt-6 pb-28 sm:px-6 sm:pt-8 lg:px-10 lg:pt-10 lg:pb-12">
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>
    </div>
  )
}
