import { expect, test } from 'vitest'
import type { Room } from '../api/types'
import { amenityLabel, capacityLabel, peopleLabel, roomNameFor, UNLISTED_ROOM } from './rooms'

const MEETING_ROOM: Room = {
  id: 'b0000000-0000-4000-8000-000000000001',
  name: 'Meeting Room',
  capacity: 10,
  description: null,
  amenities: ['display'],
  is_active: true,
}

test('every amenity code the server accepts has a readable label', () => {
  expect(
    ['display', 'video_conferencing', 'whiteboard', 'speakerphone', 'wheelchair_access'].map(amenityLabel),
  ).toEqual(['Display', 'Video conferencing', 'Whiteboard', 'Speakerphone', 'Wheelchair accessible'])
})

test('an amenity code added later still reads sensibly', () => {
  expect(amenityLabel('air_conditioning')).toBe('Air conditioning')
})

test('capacity is described only when it is known', () => {
  expect(capacityLabel({ capacity: 10 })).toBe('Up to 10 people')
  expect(capacityLabel({ capacity: 1 })).toBe('Up to 1 person')
  expect(capacityLabel({ capacity: null })).toBeNull()
})

test('people are counted in words', () => {
  expect(peopleLabel(1)).toBe('1 person')
  expect(peopleLabel(8)).toBe('8 people')
})

test('a booking’s room name comes from the room list, with a fallback for unlisted rooms', () => {
  expect(roomNameFor([MEETING_ROOM], MEETING_ROOM.id)).toBe('Meeting Room')
  expect(roomNameFor([MEETING_ROOM], 'c0000000-0000-4000-8000-000000000099')).toBe(UNLISTED_ROOM)
  expect(roomNameFor(undefined, MEETING_ROOM.id)).toBeUndefined() // not loaded yet
  expect(roomNameFor([MEETING_ROOM], undefined)).toBeUndefined()
})
