import { Component, useEffect, type ReactNode } from 'react'
import { AuthLayout } from './AuthLayout'
import { Button } from './ui/Button'

const TITLE = 'Something went wrong'

function reloadPage() {
  window.location.reload()
}

/**
 * The recovery screen: Atrium's signed-out layout (brand panel and card), a plain
 * message and Reload. It never shows the error itself. Focus starts on the heading,
 * so keyboard and screen-reader users hear what happened; the tab title says it too.
 */
export function RenderErrorScreen({ onReload = reloadPage }: { onReload?: () => void }) {
  useEffect(() => {
    document.title = `${TITLE} · Atrium`
  }, [])

  return (
    <AuthLayout title={TITLE} subtitle="Atrium couldn’t show this page." focusTitle>
      <div className="space-y-4">
        <p className="text-ink-secondary">Reloading the page usually fixes this. If it keeps happening, contact your administrator.</p>
        <Button variant="primary" className="w-full sm:h-10" onClick={onReload}>
          Reload
        </Button>
        {/* A full page load, not a client-side navigation: it starts the app afresh. */}
        <p className="text-center text-sm">
          <a href="/" className="font-medium text-accent underline-offset-2 hover:underline">
            Go to the room schedule
          </a>
        </p>
      </div>
    </AuthLayout>
  )
}

interface AppErrorBoundaryProps {
  children: ReactNode
  /** For tests; reloads the page by default. */
  onReload?: () => void
}

/**
 * The one error boundary, around every route (App.tsx). It catches only errors thrown
 * while rendering. API errors never reach it: queries and mutations report them on
 * the page (alerts with Try again, validation messages, 409 conflicts), and the 401
 * handling signs the employee out as before. Errors in event handlers and async
 * code are not render errors, so they do not reach it either.
 *
 * Once caught, the screen stays until the page is reloaded or left: a render error
 * usually comes back on the next render, so there is no in-place retry.
 */
export class AppErrorBoundary extends Component<AppErrorBoundaryProps, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true }
  }

  render() {
    return this.state.failed ? <RenderErrorScreen onReload={this.props.onReload} /> : this.props.children
  }
}
