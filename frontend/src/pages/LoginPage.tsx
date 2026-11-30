import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useLogin } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { clearSessionExpired, wasSessionExpired } from '../auth/sessionExpiry'
import { SessionGate } from '../components/SessionGate'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { TextField } from '../components/ui/Field'

interface FieldErrors {
  email?: string
  password?: string
}

function validate(email: string, password: string): FieldErrors {
  const errors: FieldErrors = {}
  if (!email.trim()) errors.email = 'Enter your work email.'
  else if (!/^\S+@\S+\.\S+$/.test(email.trim())) errors.email = 'Enter a valid email address.'
  if (!password) errors.password = 'Enter your password.'
  return errors
}

function LoginForm() {
  const login = useLogin()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})

  function submit(event: FormEvent) {
    event.preventDefault()
    if (login.isPending) return
    const found = validate(email, password)
    setErrors(found)
    if (Object.keys(found).length > 0) return
    login.mutate(
      { email: email.trim(), password },
      { onSuccess: clearSessionExpired, onError: () => setPassword('') },
    )
  }

  // One message for every rejected login: never hint whether the email exists.
  const failure = login.isError
    ? login.error instanceof ApiError && login.error.kind === 'unauthorized'
      ? 'Incorrect email or password.'
      : errorMessage(login.error)
    : null

  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center px-4 py-12">
      <h1 className="text-2xl font-semibold tracking-tight">Meeting Room Booking</h1>
      <p className="mt-1 text-sm text-muted">Sign in with your work account.</p>

      <form onSubmit={submit} noValidate className="mt-8 space-y-4">
        {wasSessionExpired() && !failure && (
          <Alert>Your session has ended. Please sign in again.</Alert>
        )}
        {failure && <Alert tone="error">{failure}</Alert>}
        <TextField
          label="Work email"
          type="email"
          name="email"
          autoComplete="username"
          autoFocus
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={errors.email}
        />
        <TextField
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={errors.password}
        />
        <Button type="submit" variant="primary" className="w-full" disabled={login.isPending}>
          {login.isPending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </main>
  )
}

export function LoginPage() {
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  // Only ever return to a path inside this app.
  const destination = from && from.startsWith('/') && !from.startsWith('//') ? from : '/'

  return (
    <SessionGate>
      {(employee) => (employee ? <Navigate to={destination} replace /> : <LoginForm />)}
    </SessionGate>
  )
}
