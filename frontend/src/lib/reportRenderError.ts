import type { ErrorInfo } from 'react'

/**
 * What the console gets when a screen fails to render: main.tsx passes this to
 * createRoot as onCaughtError, for the errors AppErrorBoundary catches.
 * In development: the error and the component stack. In production: one plain
 * line, with no message, stack or data, since an error message can quote what the
 * screen was showing.
 */
export function reportRenderError(error: unknown, info: Pick<ErrorInfo, 'componentStack'>): void {
  if (import.meta.env.DEV) console.error('Atrium: a screen failed to render.', error, info.componentStack)
  else console.error('Atrium: a screen failed to render.')
}
