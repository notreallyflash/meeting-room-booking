import { Fragment, useState, type ReactNode } from 'react'
import type { Availability, Room, ScheduledBooking } from '../../api/types'
import { agendaItems, agendaShownStart, bookingTimes, spokenBookingTimes, type AgendaItem } from '../../lib/calendar'
import { capacityText } from '../../lib/rooms'
import { bookableRanges, startOptions } from '../../lib/schedule'
import { formatTime, formatTimeRange, officeDay } from '../../lib/time'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { AmenityList, RoomStatusLine } from './RoomInfo'

const CHIPS_SHOWN = 9

interface MobileScheduleProps {
  room: Room
  day: string
  /** undefined while loading or after an error: the page shows those messages in `notices`. */
  data: Availability | undefined
  now: number
  /** The date heading, Previous/Today/Next and the date field. */
  dateControls: ReactNode
  /** Messages between the date controls and the day (loading, errors, a past or closed day). */
  notices: ReactNode
  onPickRoom: (trigger: HTMLButtonElement) => void
  onBook: (start?: number) => void
  onOpen: (booking: ScheduledBooking) => void
}

/**
 * The phone layout (below 640px): one room at a time, as in the approved design:
 * the room picker, the date controls, what the room is doing now, the times that
 * can still be booked, the day as an agenda, and the room's details. Targets are at
 * least 44px tall.
 */
export function MobileSchedule({ room, day, data, now, dateControls, notices, onPickRoom, onBook, onOpen }: MobileScheduleProps) {
  const [showAll, setShowAll] = useState(false)
  const [showEarlier, setShowEarlier] = useState(false)
  // "Show all times" and "Show earlier today" belong to one room's day: another room or day
  // starts collapsed. Reset while rendering (not by remounting, which would lose the room
  // button that the room picker returns focus to).
  const shownDay = `${room.id}:${day}`
  const [expandedFor, setExpandedFor] = useState(shownDay)
  if (expandedFor !== shownDay) {
    setExpandedFor(shownDay)
    setShowAll(false)
    setShowEarlier(false)
  }
  const todayDay = officeDay(now)
  const isToday = day === todayDay
  const isPast = day < todayDay

  const slots = data && !isPast ? startOptions(bookableRanges(data, now), data.slot_minutes) : []
  const shownSlots = showAll ? slots : slots.slice(0, CHIPS_SHOWN)

  return (
    <section aria-label="Room schedule" className="px-4 pt-4">
      <button
        type="button"
        aria-haspopup="dialog"
        aria-label={`Room: ${room.name}, ${capacityText(room).toLowerCase()}. Change room`}
        onClick={(event) => onPickRoom(event.currentTarget)}
        className="flex min-h-16 w-full items-center gap-3 rounded-[10px] border border-line-strong bg-surface px-3.5 py-2.5 text-left hover:bg-surface-sunken"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-px">
          <span className="text-xs font-semibold tracking-[0.02em] text-ink-secondary">Room</span>
          <span className="text-[1.0625rem] leading-[1.375rem] font-semibold break-words">{room.name}</span>
          <span className="text-[0.8125rem] leading-[1.125rem] text-ink-secondary">{capacityText(room)}</span>
        </span>
        <span className="inline-flex items-center gap-1 font-semibold text-accent-strong">
          Change
          <Icon name="chevron-down" />
        </span>
      </button>

      {dateControls}
      <p className="mb-3 text-[0.8125rem] leading-[1.125rem] text-ink-secondary">
        Kuwait time{data ? ` · ${data.slot_minutes}-minute slots` : ''}
      </p>

      {notices}

      {data && (
        <>
          {isToday && data.window && <RoomStatusLine data={data} now={now} isToday />}

          {data.window && !isPast && (
            <section aria-labelledby="m-times" className="mt-5">
              <h2 id="m-times" className="mb-2.5 text-base font-semibold tracking-[-0.01em]">
                Available times
              </h2>
              {slots.length === 0 ? (
                <p className="text-ink-secondary">No time left to book on this day.</p>
              ) : (
                <ul aria-label="Available times" className="grid grid-cols-[repeat(auto-fill,minmax(84px,1fr))] gap-2">
                  {shownSlots.map((start) => (
                    <li key={start}>
                      <button
                        type="button"
                        aria-label={`Book ${room.name} from ${formatTime(start)}`}
                        onClick={() => onBook(start)}
                        className="h-11 w-full rounded-md border border-line-strong bg-surface font-semibold hover:border-accent hover:bg-accent-soft"
                      >
                        {formatTime(start)}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {slots.length > CHIPS_SHOWN && (
                <button
                  type="button"
                  aria-expanded={showAll}
                  onClick={() => setShowAll(!showAll)}
                  className="mt-1.5 h-11 px-0.5 font-semibold text-accent-strong"
                >
                  {showAll ? 'Show fewer times' : `Show all ${slots.length} times`}
                </button>
              )}
            </section>
          )}

          <Button variant="primary" disabled={isPast} onClick={() => onBook()} data-book-room className="mt-3 h-12 w-full sm:h-12">
            <Icon name="plus" />
            Book this room
          </Button>

          {data.window && (
            <Agenda
              data={data}
              day={day}
              now={now}
              isToday={isToday}
              isPast={isPast}
              showEarlier={showEarlier}
              onToggleEarlier={() => setShowEarlier(!showEarlier)}
              onOpen={onOpen}
              title={isToday ? "Today's schedule" : 'Schedule'}
            />
          )}
        </>
      )}

      <section aria-labelledby="m-details" className="mt-5">
        <h2 id="m-details" className="mb-2.5 text-base font-semibold tracking-[-0.01em]">
          Room details
        </h2>
        {room.description && <p className="mb-2">{room.description}</p>}
        <AmenityList room={room} />
      </section>
    </section>
  )
}

interface AgendaProps {
  data: Availability
  day: string
  now: number
  isToday: boolean
  isPast: boolean
  showEarlier: boolean
  onToggleEarlier: () => void
  onOpen: (booking: ScheduledBooking) => void
  title: string
}

/**
 * The whole day for the room, bookings and free stretches in order. On today it
 * opens at what is happening now; what has already ended sits behind "Show earlier today".
 */
function Agenda({ data, day, now, isToday, isPast, showEarlier, onToggleEarlier, onOpen, title }: AgendaProps) {
  const bookings = new Map(data.bookings.map((booking) => [booking.id, booking]))
  const items = agendaItems(data)
  const ended = (item: AgendaItem) => isPast || (isToday && item.end <= now)
  const earlier = isToday ? items.filter(ended) : []
  const visible = items.filter((item) => showEarlier || !earlier.includes(item))
  const focus = isToday ? visible.find((item) => !earlier.includes(item)) : undefined

  return (
    <section aria-labelledby="m-agenda" className="mt-5">
      <h2 id="m-agenda" className="mb-2.5 text-base font-semibold tracking-[-0.01em]">
        {title}
      </h2>
      <ol className="overflow-hidden rounded-[10px] border border-line bg-surface">
        {earlier.length > 0 && (
          <li>
            <button
              type="button"
              aria-expanded={showEarlier}
              onClick={onToggleEarlier}
              className="min-h-11 w-full bg-surface-sunken px-3.5 text-left font-semibold text-accent-strong hover:bg-canvas-deep focus-visible:outline-offset-[-3px]"
            >
              {showEarlier
                ? 'Hide earlier today'
                : `Show earlier today · ${earlier.length} item${earlier.length === 1 ? '' : 's'}`}
            </button>
          </li>
        )}
        {visible.map((item) => {
          const past = ended(item)
          const live = isToday && item.start <= now && now < item.end
          const nowRow =
            item === focus && (item.start > now || item.kind === 'free') ? (
              <li
                key="now"
                aria-hidden="true"
                data-agenda-now
                className="grid grid-cols-[auto_1fr] items-center gap-3 border-t border-line px-3.5 py-1.5 first:border-t-0"
              >
                <span className="rounded bg-accent px-1.5 py-px text-xs font-bold text-on-accent">Now {formatTime(now)}</span>
                <span className="border-t-2 border-accent" />
              </li>
            ) : null
          const row = 'grid grid-cols-[104px_minmax(0,1fr)] gap-3 border-t border-line px-3.5 py-3 text-left'
          const shownBooking = item.kind === 'booking' ? bookings.get(item.bookingId) : undefined
          const when = (
            <span className="text-[0.8125rem] leading-[1.125rem] font-medium text-ink-secondary">
              {shownBooking ? bookingTimes(shownBooking, day) : formatTimeRange(agendaShownStart(item, now, isToday), item.end)}
            </span>
          )

          if (item.kind === 'free') {
            return (
              <Fragment key={item.start}>
                {nowRow}
                <li data-agenda-now={(item === focus && !nowRow) || undefined} className={`${row} ${past ? 'bg-past' : ''}`}>
                {when}
                <span className={`min-w-0 font-medium ${past ? 'text-ink-secondary' : ''}`}>
                  {past ? 'Not booked' : live ? 'Available now' : 'Available'}
                </span>
                </li>
              </Fragment>
            )
          }
          const booking = shownBooking
          if (!booking) return nowRow
          const own = booking.is_mine
          const fill = past
            ? `bg-past ${own ? 'shadow-[inset_3px_0_0_var(--color-past-own-edge)]' : 'shadow-[inset_3px_0_0_var(--color-past-line)]'}`
            : own
              ? 'bg-own shadow-[inset_4px_0_0_var(--color-own-edge)] hover:bg-own-hover'
              : 'bg-booked shadow-[inset_4px_0_0_var(--color-booked-edge)] hover:bg-booked-hover'
          return (
            <Fragment key={item.start}>
              {nowRow}
              <li data-agenda-now={(item === focus && !nowRow) || undefined} className="border-t border-line first:border-t-0">
              <button
                type="button"
                onClick={() => onOpen(booking)}
                aria-label={`${booking.title}, ${spokenBookingTimes(booking, day)}, ${
                  own ? 'your booking' : `booked by ${booking.booked_by}`
                }${past ? ', ended' : live ? ', in progress' : ''}. Show details`}
                className={`${row} w-full border-t-0 focus-visible:outline-offset-[-3px] ${fill}`}
              >
                {when}
                <span className="min-w-0">
                  <b className={`block break-words ${past ? 'font-medium text-ink-secondary' : 'font-semibold'}`}>{booking.title}</b>
                  <small className="block text-[0.8125rem] leading-[1.125rem] text-ink-secondary">
                    {live && (
                      <span className="mr-1 inline-block rounded-[3px] bg-accent px-[5px] align-[1px] text-[11px] leading-4 font-bold text-on-accent">
                        In progress
                      </span>
                    )}
                    {own ? 'Your booking' : booking.booked_by}
                    {past ? ' · Ended' : ''}
                  </small>
                </span>
              </button>
              </li>
            </Fragment>
          )
        })}
        {isToday && !focus && items.length > 0 && (
          // After the last item has ended (closing time): the current time at the end of the day.
          <li
            aria-hidden="true"
            data-agenda-now
            className="grid grid-cols-[auto_1fr] items-center gap-3 border-t border-line px-3.5 py-1.5 first:border-t-0"
          >
            <span className="rounded bg-accent px-1.5 py-px text-xs font-bold text-on-accent">Now {formatTime(now)}</span>
            <span className="border-t-2 border-accent" />
          </li>
        )}
      </ol>
    </section>
  )
}
