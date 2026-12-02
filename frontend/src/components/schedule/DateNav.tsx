import { addDays, isValidDay, today } from '../../lib/time'
import { Icon } from '../ui/Icon'

interface DateNavProps {
  day: string
  onChange: (day: string) => void
}

const SEGMENT =
  'inline-flex h-10 items-center justify-center text-sm font-medium text-ink hover:bg-canvas disabled:cursor-not-allowed disabled:text-muted disabled:hover:bg-transparent'

/** One segmented control (previous day, today, next day) and a date field. */
export function DateNav({ day, onChange }: DateNavProps) {
  const isToday = day === today()

  return (
    // Phones: one full-width row, the date field taking the space that is left.
    // Below 400px: the date field gets a full-width row of its own, so it is never clipped.
    <div
      className="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:flex-nowrap"
      role="group"
      aria-label="Choose a date"
    >
      <div className="inline-flex shrink-0 divide-x divide-line-strong overflow-hidden rounded-md border border-line-strong bg-surface max-[399px]:w-full">
        <button
          type="button"
          aria-label="Previous day"
          className={`${SEGMENT} w-10`}
          onClick={() => onChange(addDays(day, -1))}
        >
          <Icon name="chevron-left" />
        </button>
        <button
          type="button"
          disabled={isToday}
          className={`${SEGMENT} px-3.5 max-[399px]:flex-1`}
          onClick={() => onChange(today())}
        >
          Today
        </button>
        <button
          type="button"
          aria-label="Next day"
          className={`${SEGMENT} w-10`}
          onClick={() => onChange(addDays(day, 1))}
        >
          <Icon name="chevron-right" />
        </button>
      </div>
      <input
        type="date"
        aria-label="Go to date"
        value={day}
        onChange={(event) => {
          if (isValidDay(event.target.value)) onChange(event.target.value)
        }}
        className="h-10 min-w-0 flex-1 rounded-md border border-line-strong bg-surface px-3 text-base text-ink hover:border-booked-edge max-[399px]:basis-full sm:flex-none sm:text-sm"
      />
    </div>
  )
}
