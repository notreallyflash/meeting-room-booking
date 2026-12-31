import type { MeetingItem } from '../../api/types'
import { formatDayShort, formatTime, officeDay } from '../../lib/time'
import { Alert } from '../ui/Alert'
import { AddLine, DeleteControl, EditableText, PendingRows, SectionPanel } from './parts'
import { useItemList } from './useItemList'

/** What the meeting decided, each with when it was written down. */
export function DecisionsPanel({
  bookingId,
  items,
  editable,
}: {
  bookingId: string
  items: MeetingItem[]
  editable: boolean
}) {
  const list = useItemList(bookingId, 'decision')
  return (
    <SectionPanel id="workspace-decisions" title="Decisions">
      {list.problem && (
        <Alert tone="error" className="mt-2">
          {list.problem}
        </Alert>
      )}
      {items.length === 0 && list.pending.length === 0 ? (
        <p className="py-3 text-muted">No decisions recorded.</p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((item) => (
            <li key={item.id} className="flex items-start gap-2 py-1.5">
              <span className="min-w-0 flex-1">
                <span className="flex">
                  <EditableText
                    text={item.text}
                    label="Decision"
                    readOnly={!editable}
                    onSave={(text) => list.change({ id: item.id, text })}
                  />
                </span>
                <span className="block text-xs text-muted">
                  Recorded {formatDayShort(officeDay(item.created_at))}, {formatTime(item.created_at)}
                </span>
              </span>
              {editable && <DeleteControl what={item.text} busy={list.removing} onDelete={() => list.remove(item)} />}
            </li>
          ))}
          <PendingRows pending={list.pending} onRetry={list.retry} onRemove={list.discard} />
        </ul>
      )}
      {editable && (
        <AddLine label="Add a decision" placeholder="Add a decision and press Enter" onAdd={(text) => list.add(text)} />
      )}
    </SectionPanel>
  )
}
