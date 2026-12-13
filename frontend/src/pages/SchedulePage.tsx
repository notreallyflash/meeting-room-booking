import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { useAvailabilities } from '../api/availability'
import { ApiError, errorMessage } from '../api/client'
import { ROOMS_KEY, useRooms } from '../api/rooms'
import type { Availability, Room, ScheduledBooking } from '../api/types'
import { BookingDetailsDialog } from '../components/bookings/BookingDetailsDialog'
import { NewBookingDialog } from '../components/bookings/NewBookingDialog'
import { fromSchedule, type BookingSummary } from '../components/bookings/summary'
import { CalendarGrid, type CalendarColumn } from '../components/schedule/CalendarGrid'
import { MobileSchedule } from '../components/schedule/MobileSchedule'
import { RoomInfoButton, RoomStatusLine } from '../components/schedule/RoomInfo'
import { RoomPickerDialog } from '../components/schedule/RoomPickerDialog'
import { DatePicker, DateStepper, RoomButton, ViewSwitch } from '../components/schedule/ScheduleControls'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Icon } from '../components/ui/Icon'
import { Toast, type ToastTone } from '../components/ui/Toast'
import { calendarSyncTone, withCalendarSyncNote } from '../lib/calendarSync'
import {
  anchorTime,
  formatDayNoYear,
  formatWeekdayShort,
  formatWeekRange,
  gridSpan,
  minutesFromTop,
  ROW_PX,
  weekDays,
  weekStart,
} from '../lib/calendar'
import { capacityText, roomNameFor } from '../lib/rooms'
import { addDays, describeBooking, formatDay, formatDayShort, formatTimeRange, isValidDay, officeDay, today } from '../lib/time'
import { PHONE_QUERY, prefersReducedMotion, useMediaQuery } from '../lib/useMediaQuery'
import { useNow } from '../lib/useNow'
import { SLOW_NOTICE, useSlowNotice } from '../lib/useSlowNotice'

type View = 'day' | 'week'

/** The narrowest a room's column may be in the Day view: name, title, time and "Yours" fit. */
const DAY_COLUMN_MIN_PX = 168
type Open =
  // fromRoomInfo: opened from a room's details popover (focus returns to its button on close)
  | { kind: 'new'; roomId?: string; day: string; start?: number; fromRoomInfo?: boolean }
  | { kind: 'details'; booking: BookingSummary }
  | null

const META = 'text-[0.8125rem] leading-[1.125rem] text-ink-secondary'

/**
 * GET /availability answers 404 only for a room that is not active (backend/app/api/availability.py):
 * one deactivated since the room list was loaded. No other failure (network, 5xx) means this.
 */
function isRoomGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

function bookingCount(data: Availability): string {
  const count = data.bookings.length
  return count === 0 ? 'No bookings' : `${count} booking${count === 1 ? '' : 's'}`
}

/** A room's column heading in the Day view: name, details button, capacity and what it is doing. */
function RoomColumnHeader({
  room,
  data,
  now,
  day,
  onBook,
  onShowWeek,
}: {
  room: Room
  data: Availability
  now: number
  day: string
  onBook: () => void
  onShowWeek: () => void
}) {
  const todayDay = officeDay(now)
  return (
    <div className="min-w-0 pt-2 pr-2.5 pb-2.5 pl-3.5 max-[1099px]:pr-1.5 max-[1099px]:pb-2 max-[1099px]:pl-2.5">
      {/* Name and details button flow inline, so a long name wraps between words, never mid-word. */}
      <h2 className="inline text-[0.9375rem] leading-5 font-semibold tracking-[-0.005em] break-words">{room.name}</h2>
      <RoomInfoButton room={room} onBook={onBook} onShowWeek={onShowWeek} />
      <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 max-[1099px]:flex-col max-[1099px]:gap-0.5">
        <span className={META}>{capacityText(room)}</span>
        {!data.window ? (
          <span className={META}>Not open for booking</span>
        ) : day === todayDay ? (
          <RoomStatusLine data={data} now={now} isToday />
        ) : (
          <span className={META}>{bookingCount(data)}</span>
        )}
      </div>
    </div>
  )
}

/** A day's column heading in the Week view. */
function DayColumnHeader({ day, data, now }: { day: string; data: Availability; now: number }) {
  const todayDay = officeDay(now)
  const isToday = day === todayDay
  return (
    <div
      aria-current={isToday ? 'date' : undefined}
      className={`min-w-0 px-3 py-2.5 ${isToday ? 'shadow-[inset_0_-2px_0_var(--color-accent)]' : ''}`}
    >
      {/* A heading under the week's h1, named with the full date ("Sunday 6 December 2026"). */}
      <h2
        aria-label={formatDay(day)}
        className={`block text-[0.9375rem] leading-5 font-semibold ${isToday ? 'text-accent-strong' : ''}`}
      >
        {formatWeekdayShort(day)}
      </h2>
      <span className={`block ${META}`}>{isToday ? 'Today' : day < todayDay ? 'Past' : bookingCount(data)}</span>
    </div>
  )
}

interface FocusPlan {
  target: () => HTMLElement | null
  fallback: () => HTMLElement | null
  replaces: (element: Element) => boolean
  deadline: number
}

const find = (selector: string) => document.querySelector<HTMLElement>(selector)

/** Confirmed bookings outside the bookable window, e.g. made before office hours were set, or on a closed day. */
function OutsideWindow({
  columns,
  showWhere,
  onOpen,
}: {
  columns: { room: Room; day: string; data: Availability }[]
  showWhere: 'room' | 'day' | null
  onOpen: (booking: ScheduledBooking, room: Room) => void
}) {
  const outside = columns.flatMap(({ room, day, data }) => {
    const shown = new Set(data.intervals.map((interval) => interval.booking_id))
    return data.bookings.filter((booking) => !shown.has(booking.id)).map((booking) => ({ booking, room, day }))
  })
  if (outside.length === 0) return null
  const anyWindow = columns.some(({ data }) => data.window)
  return (
    <section>
      <h2 className="text-sm font-semibold">{anyWindow ? 'Bookings outside the regular hours' : 'Bookings on this day'}</h2>
      <ul className="mt-2 divide-y divide-line rounded-[10px] border border-line bg-surface">
        {/* An overnight booking can be outside the window on two days of a week: key by room and day too. */}
        {outside.map(({ booking, room, day }) => (
          <li key={`${room.id}:${day}:${booking.id}`}>
            <button
              type="button"
              onClick={() => onOpen(booking, room)}
              className="flex w-full flex-wrap gap-x-3 px-4 py-2.5 text-left hover:bg-surface-sunken"
            >
              {showWhere === 'room' && <span className="font-medium">{room.name}</span>}
              {showWhere === 'day' && <span className="font-medium">{formatDayNoYear(day)}</span>}
              <span>{formatTimeRange(booking.start_at, booking.end_at)}</span>
              <span className="min-w-0 font-medium break-words">{booking.title}</span>
              <span className="text-ink-secondary">
                {booking.booked_by}
                {booking.is_mine && ' (you)'}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function SchedulePage() {
  const [params, setParams] = useSearchParams()
  const requested = params.get('date')
  const day = isValidDay(requested) ? requested : today()
  const phone = useMediaQuery(PHONE_QUERY)
  // Phones always show one room's day; the Week view is for wider screens.
  const view: View = !phone && params.get('view') === 'week' ? 'week' : 'day'
  const now = useNow()
  const todayDay = today()

  // The selected room is in the URL (?room=<id>) once chosen; until then, the first by name.
  // It is the room of the Week view, of the phone layout, and the one the Book button starts on.
  const rooms = useRooms()
  const requestedRoom = params.get('room')
  const roomList = rooms.data ?? []
  const room = roomList.find((item) => item.id === requestedRoom) ?? roomList[0]
  // A link to a room that is no longer listed (deactivated, or a mistyped id).
  const roomMissing = !!requestedRoom && !!rooms.data && room?.id !== requestedRoom

  // Day: every room on the day; Week: the selected room on each day of the week; phone: one room-day.
  const days = view === 'week' ? weekDays(day) : [day]
  const shownRooms = !room ? [] : phone || view === 'week' ? [room] : roomList
  const requests = shownRooms.flatMap((item) => days.map((columnDay) => ({ day: columnDay, roomId: item.id })))
  const results = useAvailabilities(requests)
  // A room deactivated while the page is open answers 404. The Day view leaves its column out and
  // shows the other rooms; the room list is refreshed (below), which takes the room off the page.
  const gone = results.map((result) => result.isError && isRoomGone(result.error))
  const dropGone = !phone && view === 'day'
  const kept = results.filter((_, index) => !(dropGone && gone[index]))
  const loading = rooms.isPending || kept.some((result) => result.isPending)
  // If every room shown is gone there is nothing else to show: their error is, with Try again.
  const failed = (kept.length > 0 ? kept : results).filter((result) => result.isError)
  const ready = !!room && kept.length > 0 && kept.every((result) => result.data)
  const slowLoad = useSlowNotice(loading)

  const [open, setOpen] = useState<Open>(null)
  const [picking, setPicking] = useState(false)
  const [notice, setNotice] = useState<{ message: string; tone: ToastTone } | null>(null)

  // Refresh the room list once for each room found gone, then say which room left. A room is
  // acted on again only after it has left the page, so a list that still names it (say, a room
  // reactivated meanwhile) cannot start a loop of refreshes.
  const queryClient = useQueryClient()
  const goneIds = [...new Set(requests.filter((_, index) => gone[index]).map((request) => request.roomId))]
  const goneKey = goneIds.join(' ')
  const goneNames = goneIds.map((id) => roomList.find((item) => item.id === id)?.name ?? 'A room')
  const goneMessage =
    goneNames.length === 1
      ? `${goneNames[0]} is no longer available for booking.`
      : `${goneNames.join(', ')} are no longer available for booking.`
  const refreshedFor = useRef(new Set<string>())
  useEffect(() => {
    const current = goneKey ? goneKey.split(' ') : []
    const fresh = current.filter((id) => !refreshedFor.current.has(id))
    refreshedFor.current = new Set(current)
    if (fresh.length === 0) return
    void queryClient.invalidateQueries({ queryKey: ROOMS_KEY }).then(() => setNotice({ message: goneMessage, tone: 'success' }))
  }, [goneKey, goneMessage, queryClient])

  // Day view: the day is over. Week view: the whole week is over (an earlier day of the
  // current week in the URL must not block booking the rest of it).
  const isPast = view === 'week' ? weekDays(day)[6] < todayDay : day < todayDay
  const isCurrent = view === 'week' ? weekStart(day) === weekStart(todayDay) : day === todayDay
  // The day the toolbar's "Book a room" starts on: never a day that has passed.
  const bookDay = day < todayDay ? todayDay : day

  /** Show another day, room and/or view. Room and view stay in the URL once chosen; today's date does not. */
  function show(next: { day?: string; roomId?: string; view?: View }) {
    setNotice(null)
    const nextDay = next.day ?? day
    const nextRoom = next.roomId ?? (roomMissing ? null : requestedRoom)
    const nextView = next.view ?? (params.get('view') === 'week' ? 'week' : 'day')
    const query: Record<string, string> = {}
    if (nextDay !== today()) query.date = nextDay
    if (nextRoom) query.room = nextRoom
    if (nextView === 'week') query.view = 'week'
    setParams(query)
  }

  // ---- Columns, from the server's data as it is ----
  const columns: CalendarColumn[] = []
  if (ready && room) {
    results.forEach((result, index) => {
      if (dropGone && gone[index]) return
      const data = result.data!
      if (view === 'week') {
        const columnDay = days[index]
        columns.push({
          key: columnDay,
          room,
          day: columnDay,
          data,
          label: `${room.name}, ${formatDayNoYear(columnDay)}`,
          header: <DayColumnHeader day={columnDay} data={data} now={now} />,
        })
      } else {
        const columnRoom = shownRooms[index]
        columns.push({
          key: columnRoom.id,
          room: columnRoom,
          day,
          data,
          label: columnRoom.name,
          header: (
            <RoomColumnHeader
              room={columnRoom}
              data={data}
              now={now}
              day={day}
              onBook={() => setOpen({ kind: 'new', roomId: columnRoom.id, day: bookDay, fromRoomInfo: true })}
              onShowWeek={() => {
                // The details button goes with the Day view: focus moves to the Week view's room button.
                planFocus(() => find('[data-room-button]'), { waitMs: 1000 })
                show({ roomId: columnRoom.id, view: 'week' })
              }}
            />
          ),
        })
      }
    })
  }
  const span = columns.length ? gridSpan(columns) : null
  const closed = ready && !span
  const nothingBooked = ready && view === 'day' && !isPast && !!span && columns.every((column) => column.data.bookings.length === 0)

  // ---- Pinned headers and the opening position ----
  const toolbar = useRef<HTMLDivElement>(null)
  const head = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const lastGridTop = useRef(0)
  // The latest columns and span, for positioning from event handlers and deferred callbacks
  // (never a closure over an older render's bookings).
  const latest = useRef({ columns, span })
  useLayoutEffect(() => {
    latest.current = { columns, span }
  })

  /** Heights of what is pinned above the calendar rows, for sticky offsets and scrolling. */
  const measure = useCallback(() => {
    const isSticky = (element: Element | null): element is HTMLElement =>
      !!element && (element as HTMLElement).offsetParent !== null && getComputedStyle(element).position === 'sticky'
    const appBar = document.querySelector('header') // the app bar
    // While the pages are hidden (the session is being re-checked) nothing can be measured:
    // keep the last values rather than pinning everything at 0.
    if (appBar?.closest('[hidden]')) return lastGridTop.current
    const bar = toolbar.current
    const headTop = isSticky(bar)
      ? parseFloat(getComputedStyle(bar).top) + bar.offsetHeight
      : isSticky(appBar)
        ? appBar.offsetHeight
        : 0
    const gridTop = headTop + (isSticky(head.current) ? head.current.offsetHeight : 0)
    document.documentElement.style.setProperty('--head-top', `${headTop}px`)
    document.documentElement.style.setProperty('--grid-top', `${gridTop}px`)
    lastGridTop.current = gridTop
    return gridTop
  }, [])

  // Measure after every render, on resize, and whenever the toolbar or the header row change
  // size (fonts loading, a status wrapping, the pages being shown again after a session check).
  useLayoutEffect(() => {
    measure()
  })
  const hasGrid = span !== null
  useLayoutEffect(() => {
    window.addEventListener('resize', measure)
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => measure()) : null
    if (toolbar.current) observer?.observe(toolbar.current)
    if (head.current) observer?.observe(head.current)
    return () => {
      window.removeEventListener('resize', measure)
      observer?.disconnect()
    }
  }, [measure, hasGrid, view, phone])
  useEffect(
    () => () => {
      document.documentElement.style.removeProperty('--head-top')
      document.documentElement.style.removeProperty('--grid-top')
    },
    [],
  )

  /** Bring the current time (or, on another day, the first booking) to the top edge below the pinned headers. */
  const scrollToNow = useCallback(
    (smooth: boolean): boolean => {
      const { columns, span } = latest.current
      const element = body.current
      if (!element || element.offsetParent === null || !span) return false
      const now = Date.now()
      const todayDay = today()
      const pinned = measure()
      // Many rooms: the calendar is its own scroll area (CalendarGrid), with the room
      // headers pinned at its top. The page brings that area up under the toolbar, and the
      // area scrolls to the time.
      const area = element.closest<HTMLElement>('[data-calendar-scroll]')
      const headHeight = head.current?.offsetHeight ?? 0
      const bodyTop = element.getBoundingClientRect().top + window.scrollY
      const maxScroll = document.documentElement.scrollHeight - window.innerHeight
      const visiblePx = area ? area.clientHeight - headHeight : window.innerHeight - pinned
      const lastOffset = area ? area.scrollHeight - area.clientHeight : maxScroll + pinned - bodyTop
      const shown = columns.flatMap((column) =>
        column.data.intervals
          .filter((interval) => interval.status === 'booked')
          .map((interval) => ({
            start: span.start + (Date.parse(interval.start_at) - span.offsets.get(column.day)!),
            end: span.start + (Date.parse(interval.end_at) - span.offsets.get(column.day)!),
            today: column.day === todayDay,
          })),
      )
      // Times are compared on the first column's day, so a week's bookings line up by time of day.
      const hasToday = columns.some((column) => column.day === todayDay)
      const shift = hasToday ? span.offsets.get(todayDay)! - span.start : 0
      const anchor = anchorTime({
        now: now - shift,
        gridStart: span.start,
        visibleMinutes: (visiblePx / ROW_PX) * span.slotMinutes,
        isToday: hasToday,
        current: shown.filter((range) => range.today),
        shown,
        latest: span.start + (lastOffset / ROW_PX) * span.slotMinutes * 60_000,
      })
      const offset = (minutesFromTop(anchor, span.start) / span.slotMinutes) * ROW_PX
      // Show the hour label on the edge whole (it reaches 8px above its line, 11px with
      // its glyphs' room), unless a booking ends within those 11px: it would then show
      // as a sliver under the headers.
      const LABEL_PX = 11
      const labelRoom = (LABEL_PX / ROW_PX) * span.slotMinutes * 60_000
      const endsNearEdge = shown.some((range) => range.end <= anchor && range.end > anchor - labelRoom)
      const pad = endsNearEdge || anchor <= span.start ? 0 : LABEL_PX
      // The rows start exactly at the pinned edge: a booking that ends at the anchor
      // stays fully under the headers (no sliver), one that starts there is whole.
      const behavior = smooth && !prefersReducedMotion() ? 'smooth' : 'auto'
      if (area) {
        const areaTop = area.getBoundingClientRect().top + window.scrollY
        window.scrollTo({ top: Math.max(0, areaTop - (pinned - headHeight)), behavior })
        area.scrollTo({ top: Math.max(0, offset - pad), behavior })
      } else {
        window.scrollTo({ top: Math.max(0, bodyTop + offset - pinned - pad), behavior })
      }
      return true
    },
    [measure],
  )

  // Position once on load (unless the employee has already scrolled, clicked or typed),
  // and after Today has moved to today. Never on a background refresh.
  const positioned = useRef(false)
  const pendingToday = useRef(false)
  const userMoved = useRef(false)
  useEffect(() => {
    const moved = () => {
      userMoved.current = true
    }
    const events = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const
    events.forEach((name) => window.addEventListener(name, moved, { passive: true, once: true }))
    return () => events.forEach((name) => window.removeEventListener(name, moved))
  }, [])
  // The flags are cleared only once the scroll has really happened, so a cancelled attempt
  // (a development double mount, the layout changing) is simply tried again; the clock's
  // 30-second tick is not a dependency and never cancels or repeats it.
  const roomId = room?.id
  useEffect(() => {
    if (!ready || phone) return
    if (!pendingToday.current && (positioned.current || userMoved.current)) return
    let cancelled = false
    let frame = 0
    const fonts = document.fonts?.ready ?? Promise.resolve()
    void fonts.then(() => {
      if (cancelled) return
      frame = requestAnimationFrame(() => {
        const afterToday = pendingToday.current
        if (cancelled || (!afterToday && (positioned.current || userMoved.current))) return
        if (scrollToNow(afterToday)) {
          positioned.current = true
          pendingToday.current = false
        }
      })
    })
    return () => {
      cancelled = true
      cancelAnimationFrame(frame)
    }
  }, [ready, phone, scrollToNow, day, view, roomId])
  // Switching between the phone and wide layouts drops a pending Today: it belonged to the other layout.
  useEffect(() => {
    pendingToday.current = false
  }, [phone])

  // ---- Focus after a dialog or the popover closes ----
  // The browser returns focus to the element that opened a dialog; when that element is
  // gone (a slot that was just booked, a cancelled booking, the popover that opened the
  // form, a details button after "Show week") focus would fall to the page. A plan names
  // where it goes instead: `target` once it is on screen (refreshed data may take a moment
  // to render), else `fallback` after `waitMs`. It moves focus only from nowhere (the page)
  // or from what `replaces` accepts, never from where the employee has since put it.
  const focusPlan = useRef<FocusPlan | null>(null)
  useEffect(() => {
    if (!focusPlan.current || open || picking) return
    let frame = 0
    const attempt = () => {
      const plan = focusPlan.current
      if (!plan) return
      const current = document.activeElement
      const lost = !current || current === document.body || !current.isConnected || plan.replaces(current)
      if (!lost) {
        focusPlan.current = null
        return
      }
      const target = plan.target() ?? (Date.now() >= plan.deadline ? plan.fallback() : null)
      if (target) {
        focusPlan.current = null
        if (target !== current) target.focus()
        return
      }
      frame = requestAnimationFrame(attempt)
    }
    attempt()
    return () => cancelAnimationFrame(frame)
  })
  function planFocus(target: () => HTMLElement | null, options: { replaces?: (element: Element) => boolean; waitMs?: number } = {}) {
    focusPlan.current = {
      target,
      fallback: () => find('[data-slot][tabindex="0"]') ?? find('[data-book-room]') ?? find('#main h1'),
      replaces: options.replaces ?? (() => false),
      deadline: Date.now() + (options.waitMs ?? 0),
    }
  }

  /** Today: on another date, go to today (same room and view); on today, bring the current time into view. */
  function goToday() {
    if (isCurrent) {
      if (phone) {
        // What is happening now (after closing time, the end of the day's agenda); on a day
        // the room is closed, the top of the day with its notice.
        const behavior = prefersReducedMotion() ? 'auto' : 'smooth'
        const nowRow = find('[data-agenda-now]')
        if (nowRow) nowRow.scrollIntoView({ block: 'center', behavior })
        else (find('#m-agenda') ?? find('#main h1'))?.scrollIntoView({ block: 'start', behavior })
      } else scrollToNow(true)
      return
    }
    if (!phone) pendingToday.current = true
    show({ day: todayDay })
  }

  function step(direction: -1 | 1) {
    show({ day: addDays(day, direction * (view === 'week' ? 7 : 1)) })
  }

  const openBooking = (booking: ScheduledBooking, bookingRoom: Room) =>
    setOpen({ kind: 'details', booking: fromSchedule(booking, bookingRoom.id) })

  // An empty bookable day: the one hint on how to book. On wider screens it sits in the
  // pinned toolbar, because the opening scroll to the current time would otherwise hide
  // it under the toolbar; the phone layout does not scroll on opening, so it stays with
  // the other notices there.
  const emptyDayHint = nothingBooked && (
    <p
      data-empty-day-hint
      className={`rounded-[10px] border border-clay-line bg-accent-soft px-4 text-ink-secondary ${phone ? 'py-2.5' : 'basis-full py-2'}`}
    >
      Nothing is booked yet. Choose any available time to book it.
    </p>
  )

  // ---- Messages: loading, errors, and a day that cannot be booked (one at a time) ----
  const notices: ReactNode = (
    <div className="space-y-3 empty:hidden">
      {roomMissing && room && <Alert tone="warning">That room is no longer available. Showing {room.name} instead.</Alert>}
      {loading && (
        // Announced by the live region below, which stays mounted so the change is heard.
        <div className="rounded-[10px] border border-line bg-surface p-8 text-center text-ink-secondary">
          <p>Loading the schedule…</p>
          {slowLoad && <p className="mt-2 text-sm">{SLOW_NOTICE}</p>}
        </div>
      )}
      {rooms.isError && (
        <Alert
          tone="error"
          action={
            <Button size="sm" onClick={() => rooms.refetch()} disabled={rooms.isFetching}>
              Try again
            </Button>
          }
        >
          {errorMessage(rooms.error)}
        </Alert>
      )}
      {rooms.data && !room && <Alert tone="warning">No rooms are available to book.</Alert>}
      {failed.length > 0 && (
        <Alert
          tone="error"
          action={
            <Button
              size="sm"
              onClick={() => failed.forEach((result) => void result.refetch())}
              disabled={failed.some((result) => result.isFetching)}
            >
              Try again
            </Button>
          }
        >
          {errorMessage(failed[0].error)}
        </Alert>
      )}
      {ready && view === 'day' && isPast && <Alert tone="warning">This date has passed. You can view it but not book it.</Alert>}
      {ready && !isPast && closed && (
        <Alert tone="warning">
          {shownRooms.length === 1 ? "The room can't be booked on this day." : "The rooms can't be booked on this day."}
        </Alert>
      )}
      {phone && emptyDayHint}
    </div>
  )

  // Always mounted (a live region added together with its text is often not read out):
  // says which day or week is loading, and later that it is slow.
  const loadingAnnouncement = (
    <div aria-live="polite" className="sr-only">
      {loading
        ? `Loading the schedule for ${view === 'week' ? formatWeekRange(day) : formatDay(day)}.${slowLoad ? ` ${SLOW_NOTICE}` : ''}`
        : ''}
    </div>
  )

  const dialogs = (
    <>
      <Toast message={notice?.message ?? null} tone={notice?.tone} onDismiss={() => setNotice(null)} />
      {picking && rooms.data && (
        <RoomPickerDialog
          rooms={rooms.data}
          selectedId={room?.id}
          onChoose={(roomId) => show({ roomId })}
          onClose={() => setPicking(false)}
        />
      )}
      {open?.kind === 'new' && (
        <NewBookingDialog
          initialRoomId={open.roomId ?? room?.id}
          initialDay={open.day}
          initialStart={open.start}
          onClose={() => {
            const roomId = open.fromRoomInfo ? open.roomId : undefined
            if (roomId) planFocus(() => find(`[data-room-info="${roomId}"]`))
            else planFocus(() => null) // only if the opener is gone: the calendar's slot, or the heading
            setOpen(null)
          }}
          onBooked={(booking) => {
            // Focus goes to the new booking once it is drawn (from the slot just booked, or
            // from nowhere); the toolbar's and the phone's Book buttons keep it.
            planFocus(() => find(`[data-booking="${booking.id}"]`), {
              replaces: (element) => element.matches('[data-slot]'),
              waitMs: 1500,
            })
            setOpen(null)
            // Name the room unless it is the only room on screen.
            const onlyRoom = shownRooms.length === 1 ? shownRooms[0].id : null
            const where = booking.room_id !== onlyRoom ? roomNameFor(rooms.data, booking.room_id) : undefined
            setNotice({
              message: withCalendarSyncNote(describeBooking(where ? `Booked in ${where}` : 'Booked', booking), booking.calendar_sync),
              tone: calendarSyncTone(booking.calendar_sync),
            })
          }}
        />
      )}
      {open?.kind === 'details' && (
        <BookingDetailsDialog
          booking={open.booking}
          onClose={() => {
            planFocus(() => null)
            setOpen(null)
          }}
          onCancelled={(booking, calendarSync) => {
            // The booking's block is gone: focus goes to the room's first free slot at or after
            // its start that day, else that room's first free slot of the day, else the
            // calendar's current slot or the heading.
            const start = Date.parse(booking.start_at)
            planFocus(
              () => {
                const slots = [...document.querySelectorAll<HTMLElement>(`[data-slot][data-room="${booking.room_id}"]`)]
                const day = officeDay(start)
                return (
                  slots.find((slot) => slot.dataset.day === day && Number(slot.dataset.start) >= start) ??
                  slots.find((slot) => slot.dataset.day === day) ??
                  null
                )
              },
              { replaces: (element) => element.matches('[data-booking]'), waitMs: 1500 },
            )
            setOpen(null)
            setNotice({
              message: withCalendarSyncNote(describeBooking('Cancelled', booking), calendarSync, true),
              tone: calendarSyncTone(calendarSync),
            })
          }}
        />
      )}
    </>
  )

  if (phone) {
    const data = ready ? results[0].data : undefined
    return (
      <>
        {room ? (
          <MobileSchedule
            room={room}
            day={day}
            data={data}
            now={now}
            notices={notices}
            onPickRoom={() => setPicking(true)}
            onBook={(start) => setOpen({ kind: 'new', roomId: room.id, day, start })}
            onOpen={(booking) => openBooking(booking, room)}
            dateControls={
              <div className="mt-4 mb-1.5 flex flex-wrap items-center gap-2">
                <h1 aria-label={formatDay(day)} className="mb-0.5 basis-full text-xl leading-7 font-semibold tracking-[-0.015em]">
                  {formatDayShort(day)}
                </h1>
                <DateStepper unit="day" isCurrent={day === todayDay} onStep={step} onToday={goToday} touch />
                <DatePicker day={day} onChange={(next) => show({ day: next })} showLabel={false} touch />
              </div>
            }
          />
        ) : (
          <div className="px-4 pt-4">
            <h1 className="mb-3 text-xl leading-7 font-semibold">{formatDayShort(day)}</h1>
            {notices}
          </div>
        )}
        {ready && room && (
          <div className="px-4 pt-5">
            <OutsideWindow columns={[{ room, day, data: results[0].data! }]} showWhere={null} onOpen={openBooking} />
          </div>
        )}
        {loadingAnnouncement}
        {dialogs}
      </>
    )
  }

  return (
    <>
      <div
        ref={toolbar}
        className="sticky top-14 z-30 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 bg-canvas px-6 py-2.5 [@media(max-height:560px)]:static"
      >
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2.5">
          <h1 className="text-xl leading-7 font-semibold tracking-[-0.015em] whitespace-nowrap">
            {view === 'week' ? formatWeekRange(day) : formatDay(day)}
          </h1>
          <span className={META}>Kuwait time</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {view === 'week' && room && (
            <RoomButton label={`Room: ${room.name}. Change room`} onClick={() => setPicking(true)}>
              {room.name}
            </RoomButton>
          )}
          <ViewSwitch view={view} onChange={(next) => show({ view: next })} />
          <DateStepper unit={view} isCurrent={isCurrent} onStep={step} onToday={goToday} />
          <DatePicker day={day} onChange={(next) => show({ day: next })} />
          <Button
            variant="primary"
            disabled={isPast || !room}
            onClick={() => setOpen({ kind: 'new', roomId: room?.id, day: bookDay })}
          >
            <Icon name="plus" />
            Book a room
          </Button>
        </div>
        {emptyDayHint}
      </div>

      <div className="space-y-4 px-6 pb-10">
        {notices}
        {span && (
          <CalendarGrid
            label={view === 'week' ? `${room!.name}, week of ${formatWeekRange(day)}` : 'Room calendar'}
            columns={columns}
            span={span}
            now={now}
            narrow={view === 'week'}
            // Day view: rooms stay readable; with more rooms than fit, the calendar scrolls sideways.
            minColumnPx={view === 'day' ? DAY_COLUMN_MIN_PX : undefined}
            headRef={head}
            bodyRef={body}
            onBook={(bookingRoom, columnDay, start) => setOpen({ kind: 'new', roomId: bookingRoom.id, day: columnDay, start })}
            onOpen={openBooking}
          />
        )}
        {ready && (
          <OutsideWindow
            columns={columns}
            showWhere={columns.length === 1 ? null : view === 'week' ? 'day' : 'room'}
            onOpen={openBooking}
          />
        )}
      </div>
      {loadingAnnouncement}
      {dialogs}
    </>
  )
}
