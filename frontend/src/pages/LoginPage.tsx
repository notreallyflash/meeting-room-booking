import { useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { useLogin, useRegistrationStatus } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { clearSessionExpired, wasSessionExpired } from '../auth/sessionExpiry'
import { hasHeldDraft } from '../components/meeting/heldDraft'
import { AuthLayout } from '../components/AuthLayout'
import { SessionGate } from '../components/SessionGate'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { PasswordField, TextField } from '../components/ui/Field'
import { useErrorFocus } from '../lib/useErrorFocus'

interface FieldErrors {
  email?: string
  password?: string
}

interface LoginState {
  from?: string
  /** Set by the registration page after an account has been created. */
  registered?: boolean
}

function validate(email: string, password: string): FieldErrors {
  const errors: FieldErrors = {}
  if (!email.trim()) errors.email = 'Enter your work email.'
  else if (!/^\S+@\S+\.\S+$/.test(email.trim())) errors.email = 'Enter a valid email address.'
  if (!password) errors.password = 'Enter your password.'
  return errors
}

function LoginForm({ registered }: { registered: boolean }) {
  const login = useLogin()
  const registration = useRegistrationStatus()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const form = useRef<HTMLFormElement>(null)
  const focusFirstInvalid = useErrorFocus(form, login.error)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (login.isPending) return
    const found = validate(email, password)
    setErrors(found)
    if (Object.keys(found).length > 0) return focusFirstInvalid()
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
    <AuthLayout
      title="Sign in"
      subtitle="Use your work email and password."
      footer={
        registration.enabled && (
          <>
            Don’t have an account?{' '}
            <Link to="/signup" className="font-medium text-accent underline-offset-2 hover:underline">
              Sign up
            </Link>
          </>
        )
      }
    >
      <form ref={form} onSubmit={submit} noValidate className="space-y-4">
        {registered && !failure && (
          <Alert tone="success">Your account is ready. Sign in with your new password.</Alert>
        )}
        {!registered && wasSessionExpired() && !failure && (
          <Alert>
            Your session has ended. Please sign in again.
            {hasHeldDraft() &&
              ' The meeting notes you had not saved yet are kept while this page stays open, and are put back when you sign in. Closing or reloading the page discards them.'}
          </Alert>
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
        <PasswordField
          label="Password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={errors.password}
        />
        <Button type="submit" variant="primary" className="w-full" disabled={login.isPending}>
          {login.isPending ? 'Signing in…' : 'Sign in'}
        </Button>
        {/* There is no self-service reset in V1: say who can help. */}
        <p className="text-center text-xs text-muted">Forgot your password? Ask your administrator to reset it.</p>
      </form>
    </AuthLayout>
  )
}

export function LoginPage() {
  const location = useLocation()
  const state = location.state as LoginState | null
  const from = state?.from
  // Only ever return to a path inside this app.
  const destination = from && from.startsWith('/') && !from.startsWith('//') ? from : '/'

  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <Navigate to={destination} replace />
        ) : (
          <LoginForm registered={state?.registered === true} />
        )
      }
    </SessionGate>
  )
}
