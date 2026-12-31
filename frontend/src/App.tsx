import { Navigate, Route, Routes } from 'react-router'
import { AdminOnly } from './components/AdminOnly'
import { AppErrorBoundary } from './components/AppErrorBoundary'
import { ProtectedLayout } from './components/ProtectedLayout'
import { CompleteRegistrationPage } from './pages/CompleteRegistrationPage'
import { LoginPage } from './pages/LoginPage'
import { MeetingWorkspacePage } from './pages/MeetingWorkspacePage'
import { MyActionsPage } from './pages/MyActionsPage'
import { MyBookingsPage } from './pages/MyBookingsPage'
import { SchedulePage } from './pages/SchedulePage'
import { SignUpPage } from './pages/SignUpPage'

export function App() {
  return (
    // One boundary for every route: a screen that fails to render is replaced by a
    // recovery screen instead of leaving the page blank.
    <AppErrorBoundary>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/signup" element={<SignUpPage />} />
        {/* Opened from the verification email; works whether or not someone is signed in. */}
        <Route path="/register/complete" element={<CompleteRegistrationPage />} />
        <Route element={<ProtectedLayout />}>
          <Route index element={<SchedulePage />} />
          <Route path="bookings" element={<MyBookingsPage />} />
          {/* The private workspace of one of my bookings; the server refuses anyone else. */}
          <Route path="bookings/:bookingId/meeting" element={<MeetingWorkspacePage />} />
          <Route path="actions" element={<MyActionsPage />} />
          {/* Office Administrators only; the tab is shown to them alone (AppShell). */}
          <Route path="admin" element={<AdminOnly />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppErrorBoundary>
  )
}
