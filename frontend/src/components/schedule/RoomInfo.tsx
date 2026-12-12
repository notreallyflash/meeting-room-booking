import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { Availability, Room } from '../../api/types'
import { roomStatus } from '../../lib/roomStatus'
import { amenityIcon, amenityLabel, capacityText } from '../../lib/rooms'
import { bookableRanges } from '../../lib/schedule'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'

/** The room's amenities as words with icons, or a plain line when none are listed. */
export function AmenityList({ room, stacked = false }: { room: Room; stacked?: boolean }) {
  if (room.amenities.length === 0) return <p className="text-[0.8125rem] leading-[1.125rem] text-ink-secondary">No amenities listed</p>
  return (
    <ul
      aria-label="Amenities"
      className={`flex gap-x-3.5 gap-y-1.5 text-[0.8125rem] leading-[1.125rem] ${stacked ? 'flex-col' : 'flex-wrap'}`}
    >
      {room.amenities.map((code) => (
        <li key={code} className="inline-flex items-center gap-[7px]">
          <Icon name={amenityIcon(code)} className="text-ink-secondary" />
          {amenityLabel(code)}
        </li>
      ))}
    </ul>
  )
}

interface RoomInfoButtonProps {
  room: Room
  onBook: () => void
  onShowWeek: () => void
}

/**
 * The room's details button and its popover: capacity, description and amenities,
 * with Book and Show week. A non-modal dialog: focus moves into it on opening;
 * Escape (in the popover or on its button) or Close closes it and returns focus to
 * the button; a click outside or tabbing away closes it; scrolling keeps it beside the button.
 */
export function RoomInfoButton({ room, onBook, onShowWeek }: RoomInfoButtonProps) {
  const [open, setOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const panelId = useId()

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false)
    if (returnFocus) button.current?.focus()
  }, [])

  // Beside the button, inside the viewport (the popover is position: fixed).
  const place = useCallback(() => {
    const trigger = button.current?.getBoundingClientRect()
    const element = panel.current
    if (!trigger || !element) return
    const width = element.offsetWidth
    element.style.top = `${Math.max(8, Math.min(trigger.bottom + 6, window.innerHeight - element.offsetHeight - 8))}px`
    element.style.left = `${Math.max(8, Math.min(trigger.right - width, window.innerWidth - width - 8))}px`
  }, [])

  useLayoutEffect(() => {
    if (!open) return
    place()
    panel.current?.focus()
  }, [open, place])

  useEffect(() => {
    if (!open) return
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !button.current?.contains(target)) close(false)
    }
    document.addEventListener('pointerdown', onPointer)
    window.addEventListener('scroll', place, { passive: true })
    window.addEventListener('resize', place)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      window.removeEventListener('scroll', place)
      window.removeEventListener('resize', place)
    }
  }, [open, close, place])

  return (
    <>
      <button
        ref={button}
        type="button"
        aria-label={`${room.name} details`}
        data-room-info={room.id}
        title="Room details"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-haspopup="dialog"
        onClick={() => (open ? close(false) : setOpen(true))}
        onKeyDown={(event) => {
          // Escape closes the popover from its button too (after Shift+Tab back to it).
          if (event.key === 'Escape' && open) {
            event.preventDefault()
            event.stopPropagation()
            close(true)
          }
        }}
        className={`ml-0.5 inline-flex size-7 items-center justify-center rounded-md align-[-8px] ${
          open ? 'bg-ink text-white' : 'text-ink-secondary hover:bg-canvas-deep hover:text-ink'
        }`}
      >
        <Icon name="info" />
      </button>
      {open && (
        <div
          ref={panel}
          id={panelId}
          role="dialog"
          aria-labelledby={titleId}
          tabIndex={-1}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.stopPropagation()
              close(true)
            }
          }}
          onBlur={(event) => {
            // Tabbing out of the popover closes it, so it never lingers behind focus.
            const next = event.relatedTarget as Node | null
            if (next && !panel.current?.contains(next) && next !== button.current) setOpen(false)
          }}
          className="fixed z-50 w-[300px] rounded-[10px] border border-line bg-surface text-left text-ink shadow-[0_1px_2px_rgb(53_44_39/0.06),0_12px_32px_rgb(53_44_39/0.14)] focus-visible:outline-none"
          style={{ top: 0, left: 0 }}
        >
          <div className="flex items-center justify-between gap-2 pt-2.5 pr-2 pb-1 pl-4">
            <h3 id={titleId} className="text-base font-semibold tracking-[-0.01em]">
              {room.name}
            </h3>
            <button
              type="button"
              onClick={() => close(true)}
              className="inline-flex h-9 min-w-9 items-center gap-1.5 rounded-md px-2.5 font-semibold hover:bg-canvas-deep"
            >
              <Icon name="close" />
              Close
            </button>
          </div>
          <div className="grid gap-3 px-4 pb-4">
            <span className="text-[0.8125rem] leading-[1.125rem] text-ink-secondary">{capacityText(room)}</span>
            {room.description && <p className="text-[0.8125rem] leading-[1.125rem]">{room.description}</p>}
            <AmenityList room={room} stacked />
            <div className="flex gap-2">
              <Button
                variant="primary"
                onClick={() => {
                  close(false)
                  onBook()
                }}
              >
                Book
              </Button>
              <Button
                onClick={() => {
                  close(false)
                  onShowWeek()
                }}
              >
                Show week
              </Button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

/**
 * What a room is doing on a bookable day, in words and a shape (never colour alone):
 * a green ring when it is available, a dark dot when it is in use, a terracotta dot
 * when it is in use by you. Amber is never used for booked time.
 */
export function RoomStatusLine({ data, now, isToday }: { data: Availability; now: number; isToday: boolean }) {
  const status = roomStatus(data, bookableRanges(data, now), now, isToday)
  const current = data.bookings.find(
    (booking) => Date.parse(booking.start_at) <= now && now < Date.parse(booking.end_at),
  )
  const mark =
    status.tone === 'available'
      ? 'border-2 border-success'
      : status.tone === 'busy' && isToday && current?.is_mine
        ? 'bg-accent'
        : 'bg-booked-edge'
  return (
    <span className="inline-flex items-start gap-[7px] text-[0.8125rem] leading-[1.125rem] font-medium">
      <span aria-hidden="true" className={`mt-[4.5px] size-[9px] shrink-0 rounded-full ${mark}`} />
      {status.label}
      {status.tone === 'busy' && isToday && current?.is_mine && ' · yours'}
    </span>
  )
}
