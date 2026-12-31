import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { newItemId, useCreateItem, useDeleteItem, useUpdateItem, type ItemChange, type NewItem } from '../../api/meetings'
import type { ItemKind, MeetingItem } from '../../api/types'
import type { PendingItem } from './parts'

/**
 * What every list of a workspace does: add an item (shown at once, kept if saving it
 * fails), change one, delete one, and say so when a change could not be saved.
 */
export function useItemList(bookingId: string, kind: ItemKind) {
  const create = useCreateItem(bookingId)
  const update = useUpdateItem(bookingId)
  const remove = useDeleteItem(bookingId)
  const [pending, setPending] = useState<(PendingItem & { extra: Partial<NewItem> })[]>([])
  const [problem, setProblem] = useState<string | null>(null)

  const send = (item: PendingItem & { extra: Partial<NewItem> }) => {
    // The same id every time: if the first request did arrive, this one changes nothing.
    create.mutate(
      { ...item.extra, id: item.id, kind, text: item.text },
      {
        onSuccess: () => setPending((list) => list.filter((other) => other.id !== item.id)),
        onError: (error) =>
          setPending((list) =>
            list.map((other) => (other.id === item.id ? { ...other, failed: errorMessage(error) } : other)),
          ),
      },
    )
  }

  return {
    pending,
    problem,
    clearProblem: () => setProblem(null),
    add(text: string, extra: Partial<NewItem> = {}) {
      const item = { id: newItemId(), text, failed: null, extra }
      setPending((list) => [...list, item])
      send(item)
    },
    retry(item: PendingItem) {
      const found = pending.find((other) => other.id === item.id)
      if (!found) return
      setPending((list) => list.map((other) => (other.id === item.id ? { ...other, failed: null } : other)))
      send(found)
    },
    discard(item: PendingItem) {
      setPending((list) => list.filter((other) => other.id !== item.id))
    },
    change(change: ItemChange, onSuccess?: () => void) {
      setProblem(null)
      update.mutate(change, {
        onSuccess,
        onError: (error) => setProblem(`That change was not saved. ${errorMessage(error)}`),
      })
    },
    remove(item: MeetingItem) {
      setProblem(null)
      remove.mutate(item, {
        onError: (error) => setProblem(`That item was not deleted. ${errorMessage(error)}`),
      })
    },
    /** The id of an item whose change is on its way, to show it as busy. */
    changing: update.isPending ? update.variables?.id : undefined,
    removing: remove.isPending,
  }
}
