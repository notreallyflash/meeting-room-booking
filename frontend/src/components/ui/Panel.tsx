import { useId, type ReactNode } from 'react'
import { Icon, type IconName } from './Icon'

interface PanelProps {
  title: string
  /** A small icon before the title, for scanning a page of panels. */
  icon?: IconName
  /** Optional content on the right of the title row, e.g. a legend or a link. */
  aside?: ReactNode
  /** No padding around the content, for content that runs edge to edge (the timeline). */
  flush?: boolean
  /**
   * primary: the page's main content, with a divided title bar.
   * secondary: supporting information, lighter, so the main content leads.
   */
  tone?: 'primary' | 'secondary'
  /**
   * From 1024px, lay the panel out as a column whose content fills the height given
   * through className, so a scrolling child (the timeline) can take the rest.
   */
  fill?: boolean
  children: ReactNode
  className?: string
}

/**
 * A titled surface: 12px radius and a 1px border, no shadow (only dialogs and
 * notifications float). A labelled section for assistive technology.
 */
export function Panel({
  title,
  icon,
  aside,
  flush = false,
  tone = 'primary',
  fill = false,
  children,
  className = '',
}: PanelProps) {
  const titleId = useId()
  const secondary = tone === 'secondary'
  return (
    <section
      aria-labelledby={titleId}
      className={`overflow-hidden rounded-xl border border-line bg-surface ${fill ? 'lg:flex lg:flex-col' : ''} ${className}`}
    >
      <div
        className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 ${
          secondary ? 'pt-4' : 'border-b border-line py-3.5'
        }`}
      >
        <h2
          id={titleId}
          className={`flex items-center gap-2 text-sm font-semibold ${secondary ? 'text-ink-secondary' : 'text-ink'}`}
        >
          {icon && <Icon name={icon} className="text-muted" />}
          {title}
        </h2>
        {aside}
      </div>
      <div
        className={`${flush ? '' : secondary ? 'px-5 pt-3 pb-5' : 'p-5'} ${fill ? 'lg:flex lg:min-h-0 lg:flex-1 lg:flex-col' : ''}`}
      >
        {children}
      </div>
    </section>
  )
}
