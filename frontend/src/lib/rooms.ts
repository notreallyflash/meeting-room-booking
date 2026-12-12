import type { Room } from '../api/types'
import type { IconName } from '../components/ui/Icon'

/** backend/app/rooms.py: AMENITY_CODES, in words. */
export const AMENITY_LABELS: Record<string, string> = {
  display: 'Display',
  video_conferencing: 'Video conferencing',
  whiteboard: 'Whiteboard',
  speakerphone: 'Speakerphone',
  wheelchair_access: 'Wheelchair accessible',
}

const AMENITY_ICONS: Record<string, IconName> = {
  display: 'amenity-display',
  video_conferencing: 'amenity-video',
  whiteboard: 'amenity-whiteboard',
  speakerphone: 'amenity-speaker',
  wheelchair_access: 'amenity-access',
}

/** The amenity's icon, or a plain check for a code added to the server later. */
export function amenityIcon(code: string): IconName {
  return AMENITY_ICONS[code] ?? 'check'
}

/** 'video_conferencing' -> 'Video conferencing'; a code added later still reads sensibly. */
export function amenityLabel(code: string): string {
  const known = AMENITY_LABELS[code]
  if (known) return known
  const words = code.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** 'Up to 10 people', or null while the capacity is unknown (the HQ room). */
export function capacityLabel(room: Pick<Room, 'capacity'>): string | null {
  if (room.capacity === null) return null
  return `Up to ${room.capacity} ${room.capacity === 1 ? 'person' : 'people'}`
}

/** 'Up to 10 people', or 'Capacity not listed' (the HQ room): never an invented number. */
export function capacityText(room: Pick<Room, 'capacity'>): string {
  return capacityLabel(room) ?? 'Capacity not listed'
}

/** '8 people', '1 person' */
export function peopleLabel(count: number): string {
  return `${count} ${count === 1 ? 'person' : 'people'}`
}

/** Shown for a booking whose room is not in the list: deactivated since, or removed. */
export const UNLISTED_ROOM = 'Room no longer available'

/**
 * The name of a booking's room. GET /rooms lists active rooms only, so a booking in a
 * deactivated room is not found there. undefined while the list is not loaded (or failed).
 */
export function roomNameFor(rooms: Room[] | undefined, roomId: string | undefined): string | undefined {
  if (!rooms || roomId === undefined) return undefined
  return rooms.find((room) => room.id === roomId)?.name ?? UNLISTED_ROOM
}
