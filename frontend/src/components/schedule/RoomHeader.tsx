import type { ReactNode } from 'react'
import type { Availability } from '../../api/types'
import type { Range } from '../../lib/schedule'
import { roomStatus, type RoomStatusTone } from '../../lib/roomStatus'
import { Icon } from '../ui/Icon'

const TONE: Record<RoomStatusTone, string> = {
  available: 'border-success/30 bg-success-soft text-success',
  busy: 'border-warning/30 bg-warning-soft text-warning',
  neutral: 'border-line-strong bg-canvas text-ink-secondary',
}

/** "Asia/Kuwait" -> "Kuwait time": how people name it, not the technical identifier. */
function timeZoneName(zone: string): string {
  return `${(zone.split('/').pop() ?? zone).replace(/_/g, ' ')} time`
}

interface RoomHeaderProps {
  roomName: string | undefined
  data: Availability | undefined
  ranges: Range[]
  now: number
  isToday: boolean
  /** Whether the day shown can be booked (not past, and a bookable day). */
  bookable: boolean
  /** The day, as the page title. */
  title: ReactNode
  /** Date navigation and the Book action. */
  actions: ReactNode
}

/** The top of the schedule: which room, which day, and whether it is available. */
export function RoomHeader({ roomName, data, ranges, now, isToday, bookable, title, actions }: RoomHeaderProps) {
  const status = data && bookable ? roomStatus(data, ranges, now, isToday) : null

  return (
    <section className="rounded-xl border border-line bg-surface" aria-label="Room and day">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-line px-4 py-4 sm:px-6">
        <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
          <Icon name="door" size={20} />
        </span>
        {/* At least 10rem for the room name: on a narrow screen the status wraps below it. */}
        <div className="min-w-0 flex-1 basis-40">
          <p className="truncate text-base font-semibold">{roomName ?? 'Meeting room'}</p>
          {data && (
            <p className="text-xs text-muted">
              {timeZoneName(data.timezone)} · {data.slot_minutes}-minute slots
            </p>
          )}
        </div>
        {status && (
          // Phones: on its own line below the room name, never squeezing it.
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm font-medium max-sm:order-last ${TONE[status.tone]}`}
          >
            <span aria-hidden="true" className="size-2 rounded-full bg-current" />
            {status.label}
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 px-4 py-5 sm:px-6">
        <div className="min-w-0">{title}</div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">{actions}</div>
      </div>
    </section>
  )
}
