import { useEffect, useRef, type ReactNode } from 'react'
import { Brand, BrandMark, Wordmark } from './BrandMark'

interface AuthLayoutProps {
  title: string
  subtitle?: ReactNode
  children: ReactNode
  /** Shown under the card, e.g. the link between Sign in and Sign up. */
  footer?: ReactNode
  /**
   * Move keyboard focus to the title once the screen has rendered, for a screen that
   * replaces another in place (e.g. Check your email after the form), so keyboard and
   * screen-reader users start at, and hear, the new heading.
   */
  focusTitle?: boolean
}

/**
 * The signed-out screens. From 1024px: a narrow terracotta panel with the Atrium
 * mark, wordmark and descriptor centred in it (reversed, linen on terracotta,
 * 5.2:1), beside the form. Smaller screens: a compact terracotta band above the
 * form. No marketing copy: the form is the content.
 */
export function AuthLayout({ title, subtitle, children, footer, focusTitle = false }: AuthLayoutProps) {
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    // Runs after the commit, so the new screen is already in the document.
    if (focusTitle) titleRef.current?.focus()
  }, [focusTitle])

  return (
    <main className="min-h-screen lg:grid lg:grid-cols-[26rem_minmax(0,1fr)]">
      <div className="bg-accent px-6 py-5 sm:px-10 lg:flex lg:items-center lg:justify-center lg:p-12">
        <span className="lg:hidden">
          <Brand tone="reversed" size={28} />
        </span>
        <span className="hidden flex-col items-center gap-3 text-center text-canvas lg:flex">
          <BrandMark size={72} />
          <Wordmark className="text-[2.5rem] leading-none" />
          <span className="text-sm font-medium">Room scheduling</span>
        </span>
      </div>

      <div className="flex justify-center px-4 py-10 sm:px-6 sm:py-16 lg:items-center lg:py-12">
        <div className="w-full max-w-md">
          <div className="rounded-2xl border border-line bg-surface p-6 sm:p-8">
            <h1
              ref={titleRef}
              // Focusable only from code (never in the Tab order); a heading needs no ring.
              tabIndex={focusTitle ? -1 : undefined}
              className="text-2xl font-semibold tracking-tight focus-visible:outline-none"
            >
              {title}
            </h1>
            {subtitle && <p className="mt-1.5 text-muted">{subtitle}</p>}
            <div className="mt-7">{children}</div>
          </div>
          {footer && <p className="mt-6 text-center text-muted">{footer}</p>}
        </div>
      </div>
    </main>
  )
}
