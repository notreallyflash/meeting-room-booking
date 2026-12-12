import type { ReactNode } from 'react'
import { isValidDay } from '../../lib/time'
import { Icon } from '../ui/Icon'

const SEGMENT_GROUP = 'inline-flex shrink-0 overflow-hidden rounded-md border border-line-strong bg-surface'
const SEGMENT_BASE =
  'inline-flex min-w-9 items-center justify-center gap-1.5 px-3 font-semibold focus-visible:outline-offset-[-3px] [&+&]:border-l [&+&]:border-line'
const SEGMENT = `${SEGMENT_BASE} hover:bg-surface-sunken active:bg-canvas-deep`

/** Day or Week. */
export function ViewSwitch({ view, onChange }: { view: 'day' | 'week'; onChange: (view: 'day' | 'week') => void }) {
  return (
    <div role="group" aria-label="View" className={SEGMENT_GROUP}>
      {(['day', 'week'] as const).map((item) => (
        <button
          key={item}
          type="button"
          aria-pressed={view === item}
          onClick={() => onChange(item)}
          // The selected view has no hover or pressed fill: those would put its white label on a light background.
          className={`${view === item ? `${SEGMENT_BASE} bg-ink text-white` : SEGMENT} h-[34px]`}
        >
          {item === 'day' ? 'Day' : 'Week'}
        </button>
      ))}
    </div>
  )
}

interface DateStepperProps {
  unit: 'day' | 'week'
  /** The current day (or week) is shown: Today is marked, and pressing it brings the current time into view. */
  isCurrent: boolean
  onStep: (direction: -1 | 1) => void
  onToday: () => void
  touch?: boolean
}

/**
 * Previous, Today and Next. Today is never disabled: on another date it goes to
 * today; on today it brings the current time back into view. On today it carries
 * aria-current="date" and a small terracotta dot.
 */
export function DateStepper({ unit, isCurrent, onStep, onToday, touch = false }: DateStepperProps) {
  const height = touch ? 'h-11 min-w-11' : 'h-[34px]'
  return (
    <div role="group" aria-label="Change date" className={`${SEGMENT_GROUP} ${touch ? 'flex-1' : ''}`}>
      <button type="button" aria-label={`Previous ${unit}`} onClick={() => onStep(-1)} className={`${SEGMENT} ${height}`}>
        <Icon name="chevron-left" />
      </button>
      <button
        type="button"
        aria-current={isCurrent ? 'date' : undefined}
        title={isCurrent ? 'Show the current time' : 'Go to today'}
        onClick={onToday}
        className={`${SEGMENT} ${height} ${touch ? 'flex-1' : ''}`}
      >
        {isCurrent && <span aria-hidden="true" className="size-1.5 rounded-full bg-accent" />}
        Today
      </button>
      <button type="button" aria-label={`Next ${unit}`} onClick={() => onStep(1)} className={`${SEGMENT} ${height}`}>
        <Icon name="chevron-right" />
      </button>
    </div>
  )
}

/**
 * The browser's own date field, so the calendar it opens is the accessible native
 * one (keyboard, screen readers, locale). It sits transparent over a button-styled
 * face; the face carries no name of its own, the field is "Go to date".
 */
export function DatePicker({
  day,
  onChange,
  showLabel = true,
  touch = false,
}: {
  day: string
  onChange: (day: string) => void
  showLabel?: boolean
  touch?: boolean
}) {
  return (
    <span className="relative inline-flex shrink-0 rounded-md focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent">
      <span
        aria-hidden="true"
        className={`inline-flex items-center justify-center gap-[7px] rounded-md border border-line-strong bg-surface font-semibold ${
          touch ? 'size-[46px]' : `h-9 ${showLabel ? 'px-3.5 max-[1099px]:w-9 max-[1099px]:px-0' : 'w-9'}`
        }`}
      >
        <Icon name="calendar" />
        {showLabel && <span className="max-[1099px]:hidden">Go to date</span>}
      </span>
      <input
        type="date"
        aria-label="Go to date"
        value={day}
        onChange={(event) => {
          if (isValidDay(event.target.value)) onChange(event.target.value)
        }}
        onClick={(event) => {
          // Open the calendar on a click anywhere on the face, where the browser supports it.
          try {
            event.currentTarget.showPicker?.()
          } catch {
            // Not allowed here (e.g. inside a cross-origin frame): the field still works by keyboard.
          }
        }}
        className="absolute inset-0 size-full cursor-pointer opacity-0 focus-visible:outline-none"
      />
    </span>
  )
}

/** The room shown in the Week view (and on phones), as a button that opens the room picker. */
export function RoomButton({ label, children, onClick }: { label: string; children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      aria-label={label}
      onClick={onClick}
      data-room-button
      className="inline-flex h-9 max-w-60 shrink-0 items-center gap-[7px] rounded-md border border-line-strong bg-surface px-3.5 font-semibold hover:border-ink-secondary hover:bg-surface-sunken active:bg-canvas-deep"
    >
      <Icon name="door" />
      <span className="truncate">{children}</span>
      <Icon name="chevron-down" />
    </button>
  )
}
