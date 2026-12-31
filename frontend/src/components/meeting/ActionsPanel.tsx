import { useId, useRef, useState } from 'react'
import { ITEM_TEXT_MAX_LENGTH } from '../../api/meetings'
import type { MeetingItem } from '../../api/types'
import { describeDue } from '../../lib/dueDate'
import { today } from '../../lib/time'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { AssigneePicker, SharingNotice, type Assignee } from './AssigneePicker'
import { DeleteControl, INPUT, PendingRows, SectionPanel } from './parts'
import { useItemList } from './useItemList'

type List = ReturnType<typeof useItemList>

/** Someone other than me: the only people assigning shares anything with. */
function other(assignee: Assignee | null, me: Assignee): Assignee | null {
  return assignee && assignee.id !== me.id ? assignee : null
}

function ActionRow({
  item,
  me,
  editable,
  list,
}: {
  item: MeetingItem
  me: Assignee
  editable: boolean
  list: List
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.text)
  const [assignee, setAssignee] = useState<Assignee | null>(item.assignee)
  const [due, setDue] = useState(item.due_on ?? '')
  const dueId = useId()
  const due_ = describeDue(item.due_on, today(), item.state === 'open')
  const busy = list.changing === item.id

  const open = () => {
    setText(item.text)
    setAssignee(item.assignee)
    setDue(item.due_on ?? '')
    setEditing(true)
  }
  const reassigning = (assignee?.id ?? null) !== (item.assignee?.id ?? null)
  const save = () => {
    const change: Parameters<List['change']>[0] = { id: item.id }
    if (editable && text.trim() && text.trim() !== item.text) change.text = text.trim()
    if (editable && due !== (item.due_on ?? '')) change.due_on = due || null
    if (reassigning) change.assignee_id = assignee?.id ?? null
    if (Object.keys(change).length === 1) return setEditing(false)
    list.change(change, () => setEditing(false))
  }

  if (editing) {
    return (
      <li className="space-y-3 py-3">
        {editable ? (
          <input
            autoFocus
            aria-label="Action item"
            value={text}
            maxLength={ITEM_TEXT_MAX_LENGTH}
            onChange={(event) => setText(event.target.value)}
            className={INPUT}
          />
        ) : (
          <p className="font-medium">{item.text}</p>
        )}
        <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_10.5rem]">
          <AssigneePicker value={assignee} onChange={setAssignee} me={me} />
          {editable && (
            <div>
              <label htmlFor={dueId} className="mb-1 block text-sm font-medium">
                Due date <span className="font-normal text-muted">(optional)</span>
              </label>
              <input id={dueId} type="date" value={due} onChange={(event) => setDue(event.target.value)} className={INPUT} />
            </div>
          )}
        </div>
        {reassigning && <SharingNotice assignee={other(assignee, me)} previous={other(item.assignee, me)} />}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" size="sm" onClick={save} disabled={busy || (editable && !text.trim())}>
            {busy ? 'Saving…' : reassigning && other(assignee, me) ? 'Reassign and save' : 'Save'}
          </Button>
          <Button size="sm" onClick={() => setEditing(false)} disabled={busy}>
            Cancel
          </Button>
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() =>
                list.change({ id: item.id, state: item.state === 'dropped' ? 'open' : 'dropped' }, () => setEditing(false))
              }
            >
              {item.state === 'dropped' ? 'Reopen' : 'Won’t do'}
            </Button>
            {editable && <DeleteControl what={item.text} busy={list.removing} onDelete={() => list.remove(item)} />}
          </span>
        </div>
      </li>
    )
  }

  return (
    <li className="flex items-start gap-2 py-2">
      <label className="-m-3 shrink-0 p-3 sm:-m-2 sm:p-2">
        <input
          type="checkbox"
          checked={item.state === 'done'}
          disabled={item.state === 'dropped' || busy}
          onChange={(event) => list.change({ id: item.id, state: event.target.checked ? 'done' : 'open' })}
          aria-label={`Done: ${item.text}`}
          className="mt-1 block size-5 accent-accent sm:mt-0.5 sm:size-4"
        />
      </label>
      <span className="min-w-0 flex-1">
        <span className={`block break-words ${item.state === 'open' ? 'text-ink' : 'text-muted line-through'}`}>
          {item.text}
        </span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">
          {item.state === 'dropped' && <span className="font-medium text-ink-secondary">Won’t do</span>}
          {item.state === 'done' && <span className="font-medium text-success">Done</span>}
          {!item.assignee ? (
            <span>Unassigned</span>
          ) : item.assignee.active ? (
            <span>{item.assignee.id === me.id ? 'Me' : item.assignee.name}</span>
          ) : (
            <span className="font-medium text-warning">{item.assignee.name} (no longer active)</span>
          )}
          {due_ && <span className={due_.overdue ? 'font-medium text-danger' : undefined}>{due_.text}</span>}
        </span>
      </span>
      <Button size="sm" variant="ghost" onClick={open} aria-label={`Edit: ${item.text}`}>
        {item.assignee && !item.assignee.active ? 'Reassign' : 'Edit'}
      </Button>
    </li>
  )
}

/** Who will do what, by when. Each item has one owner, who is shown that item only. */
export function ActionsPanel({
  bookingId,
  items,
  editable,
  me,
}: {
  bookingId: string
  items: MeetingItem[]
  editable: boolean
  me: Assignee
}) {
  const list = useItemList(bookingId, 'action')
  const [text, setText] = useState('')
  const [assignee, setAssignee] = useState<Assignee | null>(null)
  const [due, setDue] = useState('')
  const textField = useRef<HTMLInputElement>(null)
  const dueId = useId()
  const openCount = items.filter((item) => item.state === 'open').length

  const add = () => {
    const value = text.trim()
    if (!value) return textField.current?.focus()
    list.add(value, { assignee_id: assignee?.id ?? null, due_on: due || null })
    setText('')
    setAssignee(null)
    setDue('')
    textField.current?.focus()
  }

  return (
    <SectionPanel
      id="workspace-actions"
      title="Action items"
      aside={items.length > 0 && <span className="text-xs text-muted">{openCount} open</span>}
    >
      {list.problem && (
        <Alert tone="error" className="mt-2">
          {list.problem}
        </Alert>
      )}
      {items.length === 0 && list.pending.length === 0 ? (
        <p className="py-3 text-muted">
          {editable ? 'No action items. Add one when someone takes something on.' : 'No action items.'}
        </p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((item) => (
            <ActionRow key={item.id} item={item} me={me} editable={editable} list={list} />
          ))}
          <PendingRows pending={list.pending} onRetry={list.retry} onRemove={list.discard} />
        </ul>
      )}
      {editable && (
        <div className="mt-3 space-y-3 border-t border-line pt-3">
          <input
            ref={textField}
            aria-label="New action item"
            placeholder="What needs to be done?"
            value={text}
            maxLength={ITEM_TEXT_MAX_LENGTH}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                add()
              }
            }}
            className={INPUT}
          />
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_10.5rem]">
            <AssigneePicker value={assignee} onChange={setAssignee} me={me} />
            <div>
              <label htmlFor={dueId} className="mb-1 block text-sm font-medium">
                Due date <span className="font-normal text-muted">(optional)</span>
              </label>
              <input id={dueId} type="date" value={due} onChange={(event) => setDue(event.target.value)} className={INPUT} />
            </div>
          </div>
          <SharingNotice assignee={other(assignee, me)} />
          <Button variant="primary" onClick={add} disabled={!text.trim()} className="w-full sm:w-auto">
            {other(assignee, me) ? `Add and assign to ${other(assignee, me)!.name}` : 'Add action'}
          </Button>
        </div>
      )}
    </SectionPanel>
  )
}
