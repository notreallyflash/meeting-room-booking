import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate } from 'react-router'
import { useRegister, useRegistrationStatus } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { AuthLayout } from '../components/AuthLayout'
import { SessionGate } from '../components/SessionGate'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { TextField } from '../components/ui/Field'
import { useErrorFocus } from '../lib/useErrorFocus'

const NAME_MAX = 200 // matches the backend

/** Seconds between requests from the check-your-email screen; the server's own limits still apply. */
const RESEND_COOLDOWN_SECONDS = 60

interface FieldErrors {
  fullName?: string
  email?: string
}

function validate(fullName: string, email: string): FieldErrors {
  const errors: FieldErrors = {}
  const name = fullName.trim()
  if (!name) errors.fullName = 'Enter your full name.'
  else if (name.length > NAME_MAX) errors.fullName = `Use at most ${NAME_MAX} characters.`
  if (!email.trim()) errors.email = 'Enter your work email.'
  else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) errors.email = 'Enter a valid email address.'
  return errors
}

const signInLink = (
  <Link to="/login" className="font-medium text-accent underline-offset-2 hover:underline">
    Sign in
  </Link>
)

/** "0:42" */
function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/** "42 seconds" / "about 14 minutes" */
function waitText(seconds: number): string {
  if (seconds < 60) return `${seconds} second${seconds === 1 ? '' : 's'}`
  const minutes = Math.ceil(seconds / 60)
  return `about ${minutes} minute${minutes === 1 ? '' : 's'}`
}

/** After a 429: the wait the server asked for, in seconds (the usual cooldown if it gave none). */
function serverWait(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 429) return null
  return Math.max(error.retryAfterSeconds ?? RESEND_COOLDOWN_SECONDS, 1)
}

/** Whole seconds until `until` (a Date.now() value), re-rendering every second while waiting. */
function useSecondsLeft(until: number): number {
  const [clock, setClock] = useState(() => ({ until, now: Date.now() }))
  // A new wait starts from the current time, not the last tick. Adjusted during render
  // (not by remounting), so the button keeps keyboard focus across a resend.
  if (clock.until !== until) setClock({ until, now: Date.now() })
  const left = Math.max(0, Math.ceil((until - clock.now) / 1000))
  useEffect(() => {
    if (left <= 0) return
    const timer = setInterval(() => setClock((current) => ({ ...current, now: Date.now() })), 1000)
    return () => clearInterval(timer)
  }, [left])
  return left
}

/** The resend button and its countdown. The same element throughout, so it keeps focus. */
function ResendButton({
  resendAt,
  resending,
  onResend,
}: {
  resendAt: number
  resending: boolean
  onResend: () => void
}) {
  const waitId = useId()
  const secondsLeft = useSecondsLeft(resendAt)
  const waiting = secondsLeft > 0
  // aria-disabled, not disabled: a disabled button loses keyboard focus, which would
  // drop the user to the top of the page right after a resend.
  const unavailable = waiting || resending
  return (
    <>
      <Button
        // Unavailable: only the text and border fade (as disabled buttons look), never the
        // whole button, so the focus ring it keeps stays at full contrast.
        className="w-full aria-disabled:cursor-not-allowed aria-disabled:border-line-strong/50 aria-disabled:text-ink/50 aria-disabled:hover:bg-surface aria-disabled:active:bg-surface"
        onClick={() => {
          if (!unavailable) onResend()
        }}
        aria-disabled={unavailable || undefined}
        aria-describedby={waiting ? waitId : undefined}
      >
        {resending ? 'Sending…' : 'Resend confirmation email'}
      </Button>
      {waiting && (
        // Not a live region: a countdown read out every second would be noise.
        <p id={waitId} className="text-center text-xs text-muted">
          You can resend in {clock(secondsLeft)}
        </p>
      )}
    </>
  )
}

type Notice = { tone: 'success' | 'warning' | 'error'; text: string }

interface CheckYourInboxProps {
  email: string
  message: string
  /** Date.now() value from which a resend is allowed. */
  resendAt: number
  resending: boolean
  /** What the last resend did, worded the same for every address. */
  notice: Notice | null
  onResend: () => void
  onUseDifferentEmail: () => void
}

/** What everyone sees after asking: the same whether or not the address already has an account. */
function CheckYourInbox({
  email,
  message,
  resendAt,
  resending,
  notice,
  onResend,
  onUseDifferentEmail,
}: CheckYourInboxProps) {
  return (
    <AuthLayout title="Check your email" footer={<>Back to {signInLink}</>} focusTitle>
      <div className="space-y-4">
        <Alert tone="success">{message}</Alert>
        <p className="text-ink-secondary">
          We sent it to <span className="font-medium break-all text-ink">{email}</span>. Open the
          link on this device to choose your password.
        </p>
        <p className="text-muted">
          Each link works once. Links from earlier emails keep working until they expire, 30
          minutes after each was sent. Nothing arrived? Check your spam folder. Already have an
          account? You can sign in as usual.
        </p>
        {notice && <Alert tone={notice.tone}>{notice.text}</Alert>}
        <div className="space-y-2 border-t border-line pt-4">
          <ResendButton resendAt={resendAt} resending={resending} onResend={onResend} />
          <Button variant="ghost" className="w-full" onClick={onUseDifferentEmail}>
            Use a different email
          </Button>
        </div>
      </div>
    </AuthLayout>
  )
}

interface Sent {
  request: { full_name: string; email: string }
  message: string
}

function SignUpForm() {
  const register = useRegister()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  // Kept in component memory only: never in the URL or browser storage.
  const [sent, setSent] = useState<Sent | null>(null)
  const [resendAt, setResendAt] = useState(0)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  // Back from Check your email: the name is kept, so the cursor goes to Work email.
  const [returned, setReturned] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const focusFirstInvalid = useErrorFocus(form, formError)

  function send(request: Sent['request'], resend: boolean) {
    register.mutate(request, {
      onSuccess: (answer) => {
        setSent({ request, message: answer.detail })
        setResendAt(Date.now() + RESEND_COOLDOWN_SECONDS * 1000)
        setNotice(
          resend
            ? { tone: 'success', text: 'If this address can be registered, another email is on its way.' }
            : null,
        )
      },
      onError: (error) => {
        const wait = serverWait(error)
        if (wait !== null) setResendAt(Date.now() + wait * 1000)
        const text =
          wait !== null
            ? `Too many requests for now. You can try again in ${waitText(wait)}.`
            : error instanceof ApiError && error.status === 404
              ? 'Registration is not available right now.'
              : errorMessage(error)
        if (resend) setNotice({ tone: wait !== null ? 'warning' : 'error', text })
        else setFormError(text)
      },
    })
  }

  function startOver() {
    register.reset()
    setSent(null)
    setNotice(null)
    setFormError(null)
    setErrors({})
    setEmail('')
    setReturned(true)
  }

  if (sent) {
    return (
      <CheckYourInbox
        email={sent.request.email}
        message={sent.message}
        resendAt={resendAt}
        resending={register.isPending}
        notice={notice}
        onResend={() => {
          if (!register.isPending) send(sent.request, true)
        }}
        onUseDifferentEmail={startOver}
      />
    )
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (register.isPending) return
    const found = validate(fullName, email)
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length > 0) return focusFirstInvalid()
    send({ full_name: fullName.trim(), email: email.trim() }, false)
  }

  return (
    <AuthLayout
      title="Create your account"
      subtitle="We’ll email you a link to confirm your address and choose a password."
      footer={<>Already have an account? {signInLink}</>}
    >
      <form ref={form} onSubmit={submit} noValidate className="space-y-4">
        {formError && <Alert tone="error">{formError}</Alert>}
        <TextField
          label="Full name"
          name="name"
          autoComplete="name"
          autoFocus={!returned}
          maxLength={NAME_MAX}
          value={fullName}
          onChange={(event) => setFullName(event.target.value)}
          error={errors.fullName}
        />
        <TextField
          label="Work email"
          type="email"
          name="email"
          autoComplete="email"
          autoFocus={returned}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={errors.email}
          hint="You’ll need access to this inbox."
        />
        <Button type="submit" variant="primary" className="w-full" disabled={register.isPending}>
          {register.isPending ? 'Sending…' : 'Send confirmation link'}
        </Button>
      </form>
    </AuthLayout>
  )
}

function RegistrationClosed() {
  return (
    <AuthLayout title="Registration is closed" footer={<>Back to {signInLink}</>}>
      <p className="text-ink-secondary">
        New accounts can’t be created here at the moment. Ask your administrator for an account.
      </p>
    </AuthLayout>
  )
}

export function SignUpPage() {
  const status = useRegistrationStatus()
  return (
    <SessionGate>
      {(employee) =>
        employee ? (
          <Navigate to="/" replace />
        ) : status.isPending ? (
          <p role="status" className="p-8 text-center text-sm text-muted">
            Loading…
          </p>
        ) : status.enabled ? (
          <SignUpForm />
        ) : (
          <RegistrationClosed />
        )
      }
    </SessionGate>
  )
}
