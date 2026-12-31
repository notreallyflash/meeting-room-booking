import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { useCompleteRegistration } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { AuthLayout } from '../components/AuthLayout'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { PasswordField } from '../components/ui/Field'
import { Icon } from '../components/ui/Icon'
import { useErrorFocus } from '../lib/useErrorFocus'

const PASSWORD_MIN = 12 // matches the backend
const PASSWORD_MAX = 1024

interface FieldErrors {
  password?: string
  confirm?: string
}

const startAgain = (
  <Link to="/signup" className="font-medium text-accent underline-offset-2 hover:underline">
    request a new link
  </Link>
)

/** One requirement, shown before submitting and ticked off as it is met. */
function Requirement({ met, children }: { met: boolean; children: string }) {
  return (
    <li className={`flex items-center gap-2 ${met ? 'text-success' : 'text-muted'}`}>
      {met ? (
        <Icon name="check" size={14} />
      ) : (
        <span aria-hidden="true" className="inline-block size-3.5 rounded-full border border-line-strong" />
      )}
      {children}
      <span className="sr-only">{met ? ' (met)' : ' (not met yet)'}</span>
    </li>
  )
}

/**
 * The page the emailed link opens. The token arrives in the URL fragment
 * (#...), which browsers never send to the server; it is kept in memory and
 * removed from the address bar straight away, so it does not stay in history.
 */
export function CompleteRegistrationPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const [token] = useState(() => location.hash.replace(/^#/, ''))
  const complete = useCompleteRegistration()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const form = useRef<HTMLFormElement>(null)
  const focusFirstInvalid = useErrorFocus(form, complete.error)

  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true })
  }, [location.hash, location.pathname, navigate])

  if (!token) {
    return (
      <AuthLayout title="Link not found" footer={<>Or {startAgain}</>}>
        <p className="text-ink-secondary">
          Open the link from your confirmation email again. It works once, for 30 minutes.
        </p>
      </AuthLayout>
    )
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (complete.isPending) return
    const found: FieldErrors = {}
    if (password.length < PASSWORD_MIN) found.password = `Use at least ${PASSWORD_MIN} characters.`
    else if (password.length > PASSWORD_MAX) found.password = `Use at most ${PASSWORD_MAX} characters.`
    if (!confirm) found.confirm = 'Enter the password again.'
    else if (confirm !== password) found.confirm = 'The passwords do not match.'
    setErrors(found)
    if (Object.keys(found).length > 0) return focusFirstInvalid()
    complete.mutate(
      { token, password },
      { onSuccess: () => navigate('/login', { replace: true, state: { registered: true } }) },
    )
  }

  // 410: a genuine link whose time ran out. 400: used, tampered or not valid (one answer for all).
  const expired = complete.error instanceof ApiError && complete.error.status === 410
  const linkProblem = complete.error instanceof ApiError && complete.error.status === 400
  const failure = complete.isError && !linkProblem && !expired ? errorMessage(complete.error) : null

  if (expired) {
    return (
      <AuthLayout title="This link has expired">
        <div className="space-y-5">
          <p className="text-ink-secondary">
            Confirmation links work for 30 minutes. Ask for a new one and use it within
            that time.
          </p>
          <Link
            to="/signup"
            className="inline-flex h-11 w-full items-center justify-center rounded-md bg-accent px-4 text-sm font-medium text-on-accent hover:bg-accent-strong sm:h-10"
          >
            Request a new link
          </Link>
        </div>
      </AuthLayout>
    )
  }

  if (linkProblem) {
    return (
      <AuthLayout title="This link can’t be used" footer={<>Then {startAgain}</>}>
        <Alert tone="warning">{errorMessage(complete.error)}</Alert>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout title="Choose your password" subtitle="Last step: your email address is confirmed.">
      <form ref={form} onSubmit={submit} noValidate className="space-y-4">
        {failure && <Alert tone="error">{failure}</Alert>}
        <PasswordField
          label="Password"
          name="new-password"
          autoComplete="new-password"
          autoFocus
          maxLength={PASSWORD_MAX}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={errors.password}
        />
        <PasswordField
          label="Confirm password"
          name="confirm-password"
          autoComplete="new-password"
          maxLength={PASSWORD_MAX}
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
          error={errors.confirm}
        />
        <ul className="space-y-1 text-sm" aria-label="Password requirements">
          <Requirement met={password.length >= PASSWORD_MIN}>
            {`At least ${PASSWORD_MIN} characters`}
          </Requirement>
          <Requirement met={confirm.length > 0 && confirm === password}>
            Both passwords match
          </Requirement>
        </ul>
        <Button type="submit" variant="primary" className="w-full" disabled={complete.isPending}>
          {complete.isPending ? 'Creating account…' : 'Create account'}
        </Button>
      </form>
    </AuthLayout>
  )
}
