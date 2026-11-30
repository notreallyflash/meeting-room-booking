import { addDays, isValidDay, today } from '../../lib/time'
import { Button } from '../ui/Button'

interface DateNavProps {
  day: string
  onChange: (day: string) => void
}

export function DateNav({ day, onChange }: DateNavProps) {
  const isToday = day === today()

  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Choose a date">
      <div className="flex">
        <Button
          aria-label="Previous day"
          className="rounded-r-none px-3"
          onClick={() => onChange(addDays(day, -1))}
        >
          <span aria-hidden="true">‹</span>
        </Button>
        <Button
          aria-label="Next day"
          className="-ml-px rounded-l-none px-3"
          onClick={() => onChange(addDays(day, 1))}
        >
          <span aria-hidden="true">›</span>
        </Button>
      </div>
      <Button disabled={isToday} onClick={() => onChange(today())}>
        Today
      </Button>
      <input
        type="date"
        aria-label="Go to date"
        value={day}
        onChange={(event) => {
          if (isValidDay(event.target.value)) onChange(event.target.value)
        }}
        className="h-10 rounded-md border border-line bg-surface px-3 text-sm text-ink"
      />
    </div>
  )
}
