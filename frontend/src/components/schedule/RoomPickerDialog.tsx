import type { Room } from '../../api/types'
import { capacityText } from '../../lib/rooms'
import { Button } from '../ui/Button'
import { Dialog } from '../ui/Dialog'
import { AmenityList } from './RoomInfo'

interface RoomPickerDialogProps {
  rooms: Room[]
  selectedId: string | undefined
  onChoose: (roomId: string) => void
  onClose: () => void
}

/**
 * Choose the room shown on a phone and in the Week view: every room with its
 * capacity and amenities, as one radio group. Choosing shows the room at once;
 * "Show this room" closes the dialog. Focus starts on the room shown and returns
 * to the button that opened the dialog (native dialog).
 */
export function RoomPickerDialog({ rooms, selectedId, onChoose, onClose }: RoomPickerDialogProps) {
  return (
    <Dialog title="Choose a room" onClose={onClose}>
      <fieldset className="-mx-3 grid gap-1">
        <legend className="sr-only">Room</legend>
        {rooms.map((room) => (
          <label
            key={room.id}
            className="grid cursor-pointer grid-cols-[18px_minmax(0,1fr)] items-start gap-x-3.5 gap-y-1 rounded-md border border-transparent p-3 hover:bg-surface-sunken has-checked:border-clay-line has-checked:bg-accent-soft"
          >
            <input
              type="radio"
              name="room-choice"
              value={room.id}
              checked={room.id === selectedId}
              onChange={() => onChoose(room.id)}
              data-autofocus={room.id === selectedId || undefined}
              className="mt-px size-[18px] accent-accent"
            />
            <span className="min-w-0">
              <span className="block text-[0.9375rem] leading-5 font-semibold break-words">{room.name}</span>
              <span className="block text-[0.8125rem] leading-[1.125rem] text-ink-secondary">{capacityText(room)}</span>
              <span className="mt-1.5 block text-ink-secondary">
                <AmenityList room={room} />
              </span>
            </span>
          </label>
        ))}
      </fieldset>
      <Button variant="primary" onClick={onClose} className="mt-4 w-full sm:h-11">
        Show this room
      </Button>
    </Dialog>
  )
}
