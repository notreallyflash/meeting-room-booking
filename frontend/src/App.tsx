import { Navigate, Route, Routes } from 'react-router'
import { ProtectedLayout } from './components/ProtectedLayout'
import { CompleteRegistrationPage } from './pages/CompleteRegistrationPage'
import { LoginPage } from './pages/LoginPage'
import { MyBookingsPage } from './pages/MyBookingsPage'
import { SchedulePage } from './pages/SchedulePage'
import { SignUpPage } from './pages/SignUpPage'

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignUpPage />} />
      {/* Opened from the verification email; works whether or not someone is signed in. */}
      <Route path="/register/complete" element={<CompleteRegistrationPage />} />
      <Route element={<ProtectedLayout />}>
        <Route index element={<SchedulePage />} />
        <Route path="bookings" element={<MyBookingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
