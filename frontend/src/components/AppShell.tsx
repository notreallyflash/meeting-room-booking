import type { ReactNode } from 'react'
import { NavLink } from 'react-router'
import { useLogout } from '../api/auth'
import type { Employee } from '../api/types'
import { clearSessionExpired } from '../auth/sessionExpiry'
import { Button } from './ui/Button'

const NAV = [
  { to: '/', label: 'Room Schedule', end: true },
  { to: '/bookings', label: 'My Bookings', end: false },
]

export function AppShell({ employee, children }: { employee: Employee; children: ReactNode }) {
  const logout = useLogout()

  return (
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center gap-x-6 gap-y-1 px-4 py-2 sm:px-6">
          <p className="py-1.5 text-sm font-semibold tracking-tight">Meeting Room Booking</p>
          <nav aria-label="Main" className="order-last -mx-2 flex w-full gap-1 sm:order-none sm:w-auto">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded-md px-2 py-1.5 text-sm ${
                    isActive ? 'font-medium text-ink underline decoration-accent decoration-2 underline-offset-8' : 'text-muted hover:text-ink'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-2">
            <span className="truncate text-sm text-muted" title={employee.email}>
              <span className="sr-only">Signed in as </span>
              {employee.full_name}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={logout.isPending}
              onClick={() => {
                clearSessionExpired()
                logout.mutate()
              }}
            >
              Log out
            </Button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-4xl px-4 py-6 sm:px-6 sm:py-8">
        {children}
      </main>
    </div>
  )
}
