import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { errorMessage } from '../api/client'
import { useAssignedByMe, useAssignedToMe, useSetMyActionStatus } from '../api/meetings'
import type { AssignedAction, DelegatedAction, ItemState } from '../api/types'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Icon } from '../components/ui/Icon'
import { describeDue } from '../lib/dueDate'
import { formatDay, today } from '../lib/time'

type View = 'to-me' | 'by-me'

function StateWords({ state }: { state: ItemState }) {
  if (state === 'done') return <span className="font-medium text-success">Done</span>
  if (state === 'dropped') return <span className="font-medium text-ink-secondary">Won’t do</span>
  return null
}

function Due({ dueOn, open }: { dueOn: string | null; open: boolean }) {
  const due = describeDue(dueOn, today(), open)
  if (!due) return null
  return <span className={due.overdue ? 'font-medium text-danger' : undefined}>{due.text}</span>
}

function Row({ struck, lead, text, meta, aside }: { struck: boolean; lead?: ReactNode; text: string; meta: ReactNode; aside?: ReactNode }) {
  return (
    <li className="flex items-start gap-3 px-4 py-3 sm:px-5">
      {lead}
      <span className="min-w-0 flex-1">
        <span className={`block break-words ${struck ? 'text-muted line-through' : 'font-medium text-ink'}`}>{text}</span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">{meta}</span>
      </span>
      {aside}
    </li>
  )
}

const OPEN_MEETING =
  'inline-flex h-11 shrink-0 items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-semibold text-ink hover:bg-surface-sunken sm:h-8'

function AssignedToMe({ actions }: { actions: AssignedAction[] }) {
  const setStatus = useSetMyActionStatus()
  return (
    <>
      {setStatus.isError && (
        <Alert tone="error" className="mb-4">
          That action could not be updated. It may have been reassigned, closed or removed. {errorMessage(setStatus.error)}
        </Alert>
      )}
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface" aria-label="Assigned to me">
        {actions.map((action) => (
          <Row
            key={action.id}
            struck={action.state !== 'open'}
            text={action.text}
            lead={
              <label className="-m-3 shrink-0 p-3 sm:-m-2 sm:p-2">
                <input
                  type="checkbox"
                  checked={action.state === 'done'}
                  // "Won't do" was the organiser's call; it is not the assignee's to undo.
                  disabled={action.state === 'dropped' || (setStatus.isPending && setStatus.variables?.id === action.id)}
                  onChange={(event) => setStatus.mutate({ id: action.id, state: event.target.checked ? 'done' : 'open' })}
                  aria-label={`Done: ${action.text}`}
                  className="mt-0.5 block size-5 accent-accent"
                />
              </label>
            }
            meta={
              <>
                <StateWords state={action.state} />
                <Due dueOn={action.due_on} open={action.state === 'open'} />
                <span>
                  From {action.meeting.title}, {formatDay(action.meeting.date)}, {action.meeting.room_name}, booked by{' '}
                  {action.booking_id ? 'you' : action.meeting.booked_by}
                </span>
              </>
            }
            aside={
              // Only for my own bookings: an assignee cannot open someone else's meeting.
              action.booking_id && (
                <Link to={`/bookings/${action.booking_id}/meeting`} className={OPEN_MEETING}>
                  Open meeting
                </Link>
              )
            }
          />
        ))}
      </ul>
      <p className="mt-4 flex items-start gap-2 text-sm text-ink-secondary">
        <Icon name="lock" className="mt-0.5 shrink-0" />
        You see the actions assigned to you, not the rest of a meeting’s notes.
      </p>
    </>
  )
}

function AssignedByMe({ actions }: { actions: DelegatedAction[] }) {
  return (
    <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface" aria-label="Assigned by me">
      {actions.map((action) => (
        <Row
          key={action.id}
          struck={action.state !== 'open'}
          text={action.text}
          meta={
            <>
              {action.assignee.active ? (
                <span>{action.assignee.name}</span>
              ) : (
                <span className="font-medium text-warning">{action.assignee.name} (no longer active)</span>
              )}
              {action.state === 'open' ? <span>Open</span> : <StateWords state={action.state} />}
              <Due dueOn={action.due_on} open={action.state === 'open'} />
              <span>
                From {action.meeting_title}, {formatDay(action.meeting_date)}
              </span>
            </>
          }
          aside={
            <Link to={`/bookings/${action.booking_id}/meeting`} className={OPEN_MEETING}>
              Open meeting
            </Link>
          }
        />
      ))}
    </ul>
  )
}

/** What I owe, and what I am waiting for, across every meeting. */
export function MyActionsPage() {
  const [params, setParams] = useSearchParams()
  const view: View = params.get('view') === 'by-me' ? 'by-me' : 'to-me'
  const toMe = useAssignedToMe()
  const byMe = useAssignedByMe(view === 'by-me')
  const current = view === 'to-me' ? toMe : byMe
  const openCount = toMe.data?.filter((action) => action.state === 'open').length ?? 0

  return (
    <div className="mx-auto max-w-4xl">
      <h1 className="text-2xl font-semibold tracking-tight sm:text-[1.75rem] sm:leading-9">My Actions</h1>
      <p className="mt-1 text-muted">Action items from meetings: yours, and the ones you gave to others.</p>

      <div className="mt-6 inline-flex rounded-lg border border-line bg-surface p-1" role="group" aria-label="Which actions to show">
        {(
          [
            { id: 'to-me', label: 'Assigned to me' },
            { id: 'by-me', label: 'Assigned by me' },
          ] as const
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={view === item.id}
            onClick={() => setParams(item.id === 'to-me' ? {} : { view: item.id })}
            className={`flex h-11 items-center gap-2 rounded-md px-4 text-sm font-medium sm:h-10 ${
              view === item.id ? 'bg-ink text-white' : 'text-ink-secondary hover:bg-canvas-deep hover:text-ink'
            }`}
          >
            {item.label}
            {item.id === 'to-me' && openCount > 0 && <span aria-label={`${openCount} open`}>({openCount})</span>}
          </button>
        ))}
      </div>

      <div className="mt-6">
        {current.isPending && (
          <p role="status" className="rounded-xl border border-line bg-surface px-5 py-4 text-muted">
            Loading your actions…
          </p>
        )}
        {current.isError && (
          <Alert
            tone="error"
            action={
              <Button size="sm" onClick={() => void current.refetch()} disabled={current.isFetching}>
                Try again
              </Button>
            }
          >
            {errorMessage(current.error)}
          </Alert>
        )}
        {current.data?.length === 0 && (
          <p className="rounded-xl border border-line bg-surface px-5 py-10 text-center text-muted">
            {view === 'to-me' ? 'Nothing is assigned to you.' : 'You haven’t assigned anything to anyone.'}
          </p>
        )}
        {view === 'to-me' && toMe.data && toMe.data.length > 0 && <AssignedToMe actions={toMe.data} />}
        {view === 'by-me' && byMe.data && byMe.data.length > 0 && <AssignedByMe actions={byMe.data} />}
      </div>
    </div>
  )
}
