import { Link } from 'react-router'
import { useSession } from '../api/auth'
import { AdminPage } from '../pages/AdminPage'
import { Alert } from './ui/Alert'

/**
 * The Admin page for Office Administrators; a plain notice for anyone else who
 * opens /admin directly. This is only what the app shows: the server refuses every
 * admin request from a non-administrator (403) whatever the app does.
 */
export function AdminOnly() {
  const session = useSession()
  if (session.data?.role === 'admin') return <AdminPage />
  return (
    <div className="max-w-xl space-y-3">
      <h1 className="text-2xl font-semibold">Admin</h1>
      <Alert tone="warning">This page is for Office Administrators.</Alert>
      <Link to="/" className="text-sm font-semibold text-accent-strong underline">
        Back to the room schedule
      </Link>
    </div>
  )
}
