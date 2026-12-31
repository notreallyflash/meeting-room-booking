import { useRef } from 'react'
import { errorMessage } from '../../api/client'
import { useReorderAgenda } from '../../api/meetings'
import type { MeetingItem } from '../../api/types'
import { Alert } from '../ui/Alert'
import { AddLine, DeleteControl, EditableText, IconButton, PendingRows, SectionPanel } from './parts'
import { useItemList } from './useItemList'

/** The topics to cover, in order. Ticking one records that it was discussed. */
export function AgendaPanel({
  bookingId,
  items,
  editable,
  autoFocus,
}: {
  bookingId: string
  items: MeetingItem[]
  editable: boolean
  autoFocus: boolean
}) {
  const list = useItemList(bookingId, 'agenda')
  const reorder = useReorderAgenda(bookingId)
  const rows = useRef(new Map<string, HTMLButtonElement>())
  const discussed = items.filter((item) => item.state === 'done').length

  const move = (index: number, by: -1 | 1) => {
    const target = index + by
    if (target < 0 || target >= items.length) return
    const ids = items.map((item) => item.id)
    ;[ids[index], ids[target]] = [ids[target], ids[index]]
    reorder.mutate(ids)
    // Keep the keyboard on the item that moved.
    setTimeout(() => rows.current.get(items[index].id)?.focus(), 0)
  }

  return (
    <SectionPanel
      id="workspace-agenda"
      title="Agenda"
      aside={
        items.length > 0 && (
          <span className="text-xs text-muted">
            {discussed} of {items.length} discussed
          </span>
        )
      }
    >
      {list.problem && (
        <Alert tone="error" className="mt-2">
          {list.problem}
        </Alert>
      )}
      {reorder.isError && (
        <Alert tone="error" className="mt-2">
          The order was not saved. {errorMessage(reorder.error)}
        </Alert>
      )}
      {items.length === 0 && list.pending.length === 0 ? (
        <p className="py-3 text-muted">
          {editable ? 'No agenda yet. Add the topics you want to cover.' : 'No agenda was written.'}
        </p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((item, index) => (
            <li key={item.id} className="flex items-start gap-2 py-1.5">
              {/* The label's padding is part of the tap target: 44px on a phone. */}
              <label className="-m-3 shrink-0 p-3 sm:-m-2 sm:p-2">
                <input
                  type="checkbox"
                  checked={item.state === 'done'}
                  disabled={!editable || list.changing === item.id}
                  onChange={(event) => list.change({ id: item.id, state: event.target.checked ? 'done' : 'open' })}
                  aria-label={`Discussed: ${item.text}`}
                  className="mt-2.5 block size-5 accent-accent sm:mt-2 sm:size-4"
                />
              </label>
              <EditableText
                text={item.text}
                label="Agenda topic"
                struck={item.state === 'done'}
                readOnly={!editable}
                onSave={(text) => list.change({ id: item.id, text })}
                focusRef={(element) => {
                  if (element) rows.current.set(item.id, element)
                  else rows.current.delete(item.id)
                }}
                onKeyDown={(event) => {
                  if (!event.altKey) return
                  if (event.key === 'ArrowUp') {
                    event.preventDefault()
                    move(index, -1)
                  }
                  if (event.key === 'ArrowDown') {
                    event.preventDefault()
                    move(index, 1)
                  }
                }}
              />
              {editable && (
                <span className="flex shrink-0 items-center">
                  <IconButton
                    icon="chevron-up"
                    label={`Move up: ${item.text}`}
                    disabled={index === 0}
                    onClick={() => move(index, -1)}
                  />
                  <IconButton
                    icon="chevron-down"
                    label={`Move down: ${item.text}`}
                    disabled={index === items.length - 1}
                    onClick={() => move(index, 1)}
                  />
                  <DeleteControl what={item.text} busy={list.removing} onDelete={() => list.remove(item)} />
                </span>
              )}
            </li>
          ))}
          <PendingRows pending={list.pending} onRetry={list.retry} onRemove={list.discard} />
        </ul>
      )}
      {editable && (
        <AddLine
          label="Add a topic"
          placeholder="Add a topic and press Enter"
          onAdd={(text) => list.add(text)}
          autoFocus={autoFocus}
        />
      )}
    </SectionPanel>
  )
}
