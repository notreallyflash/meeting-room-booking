import { useEffect, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router'
import { useLogout } from '../api/auth'
import { useAssignedToMe } from '../api/meetings'
import type { Employee } from '../api/types'
import { clearSessionExpired } from '../auth/sessionExpiry'
import { initials } from '../lib/initials'
import { PHONE_QUERY, useMediaQuery } from '../lib/useMediaQuery'
import { Brand } from './BrandMark'
import { Icon } from './ui/Icon'

const PRODUCT_NAME = 'Atrium'

/** short: the label in the phone's bottom bar, where three sections share 375px. */
type NavItem = { to: string; label: string; short?: string; end: boolean }

const NAV: NavItem[] = [
  { to: '/', label: 'Room Schedule', short: 'Schedule', end: true },
  { to: '/bookings', label: 'My Bookings', short: 'Bookings', end: false },
  { to: '/actions', label: 'My Actions', short: 'Actions', end: false },
]
/** Shown only to Office Administrators; the server checks the role on every admin request. */
const ADMIN_NAV: NavItem[] = [...NAV, { to: '/admin', label: 'Admin', end: false }]

/** "Room Schedule · Atrium" in the browser tab, back to the plain name on leaving. */
function usePageTitle(pathname: string, nav: NavItem[]) {
  const page = nav.find((item) => (item.end ? pathname === item.to : pathname.startsWith(item.to)))
  useEffect(() => {
    document.title = page ? `${page.label} · ${PRODUCT_NAME}` : PRODUCT_NAME
    return () => {
      document.title = PRODUCT_NAME
    }
  }, [page])
}

/**
 * The product frame: one light, 56px app bar (Clay & Linen).
 * - From 640px: the atrium lockup, the sections as tabs (two, or three with Admin
 *   for an Office Administrator) with a terracotta
 *   underline, and the signed-in employee with Log out on the right. The name and
 *   email are shown from 1200px; below that only the initials (the name stays
 *   available to screen readers).
 * - Below 640px: the same app bar without the tabs; the sections move to a
 *   bottom bar within thumb reach, with 56px targets and labels on one line
 *   ("Room Schedule" is shortened to "Schedule" there, so three sections fit 320px).
 */
export function AppShell({ employee, children }: { employee: Employee; children: ReactNode }) {
  const logout = useLogout()
  const { pathname } = useLocation()
  const nav = employee.role === 'admin' ? ADMIN_NAV : NAV
  const phone = useMediaQuery(PHONE_QUERY)
  usePageTitle(pathname, nav)
  // How many open action items are assigned to me, beside the My Actions tab.
  const assigned = useAssignedToMe()
  const openActions = assigned.data?.filter((action) => action.state === 'open').length ?? 0

  return (
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>

      {/* Short viewports and 200% zoom: nothing is pinned, so the content keeps the screen. */}
      <header className="sticky top-0 z-30 border-b border-line bg-surface [@media(max-height:560px)]:static">
        <div className="flex h-14 items-center gap-3 pr-2 pl-4 sm:gap-7 sm:px-6">
          <Link
            to="/"
            aria-label={`${PRODUCT_NAME}, Room Schedule`}
            className="inline-flex min-h-11 items-center rounded-md"
          >
            <Brand size={26} />
          </Link>

          <nav
            aria-label="Main"
            className="fixed inset-x-0 bottom-0 z-30 flex h-14 border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] sm:static sm:h-auto sm:gap-0.5 sm:self-stretch sm:border-0 sm:bg-transparent sm:pb-0"
          >
            {nav.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                // The phone shows the short label; the link keeps its full name ("Schedule" is
                // part of it, so speech input by the visible word still works).
                aria-label={
                  item.to === '/actions' && openActions > 0
                    ? `${item.label}, ${openActions} open`
                    : item.short
                      ? item.label
                      : undefined
                }
                className={({ isActive }) =>
                  `relative inline-flex min-w-0 flex-1 items-center justify-center px-2 text-sm font-semibold whitespace-nowrap focus-visible:outline-offset-[-4px] sm:flex-none sm:px-3 ${
                    isActive ? 'text-ink' : 'text-ink-secondary hover:text-ink'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {phone && item.short ? item.short : item.label}
                    {item.to === '/actions' && openActions > 0 && (
                      <span
                        aria-hidden="true"
                        data-open-actions
                        className="ml-1.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-clay px-1 text-xs font-bold text-accent-strong"
                      >
                        {openActions}
                      </span>
                    )}
                    {/* Active marker: under the tab in the app bar, on top in the bottom bar. */}
                    {isActive && (
                      <span
                        aria-hidden="true"
                        className="absolute inset-x-[28%] -top-px h-0.5 rounded-full bg-accent sm:inset-x-3 sm:top-auto sm:-bottom-px"
                      />
                    )}
                  </>
                )}
              </NavLink>
            ))}
          </nav>

          <div className="ml-auto flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden="true"
              className="inline-flex size-[30px] shrink-0 items-center justify-center rounded-full bg-clay text-xs font-bold text-accent-strong"
            >
              {initials(employee.full_name)}
            </span>
            <span className="min-w-0 max-[1199px]:sr-only">
              <span className="block truncate text-[0.8125rem] leading-[1.0625rem] font-medium" title={employee.full_name}>
                <span className="sr-only">Signed in as </span>
                {employee.full_name}
              </span>
              <span className="block truncate text-xs text-ink-secondary" title={employee.email}>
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
              className="inline-flex size-11 shrink-0 items-center justify-center rounded-md text-ink hover:bg-canvas-deep active:bg-line disabled:opacity-50 sm:size-10"
            >
              <Icon name="log-out" size={18} />
            </button>
          </div>
        </div>
      </header>

      {/*
        Below 640px, bottom padding keeps content clear of the bottom bar. The room
        schedule uses the full width and lays out its own toolbar and padding; other
        pages sit in a centred column.
      */}
      {pathname === '/' ? (
        <main id="main" className="min-w-0 pb-24 sm:pb-0">
          {children}
        </main>
      ) : (
        <main id="main" className="min-w-0 px-4 pt-6 pb-24 sm:px-6 sm:pt-8 sm:pb-12">
          <div className="mx-auto max-w-6xl">{children}</div>
        </main>
      )}
    </div>
  )
}
