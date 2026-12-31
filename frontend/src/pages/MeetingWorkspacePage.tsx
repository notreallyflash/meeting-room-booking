import { useEffect, useRef, useState } from 'react'
import { Link, useBlocker, useParams } from 'react-router'
import { useSession } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { useWorkspace } from '../api/meetings'
import type { Employee, Workspace } from '../api/types'
import { ActionsPanel } from '../components/meeting/ActionsPanel'
import { AgendaPanel } from '../components/meeting/AgendaPanel'
import { DecisionsPanel } from '../components/meeting/DecisionsPanel'
import { NotesPanel } from '../components/meeting/NotesPanel'
import { useNotesAutosave } from '../components/meeting/useNotesAutosave'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Dialog } from '../components/ui/Dialog'
import { Icon } from '../components/ui/Icon'
import { summaryText } from '../lib/meetingSummary'
import { formatDay, formatTimeRange, officeDay } from '../lib/time'
import { PHONE_QUERY, useMediaQuery } from '../lib/useMediaQuery'
import { useNow } from '../lib/useNow'
import { SLOW_NOTICE, useSlowNotice } from '../lib/useSlowNotice'

type Section = 'agenda' | 'notes' | 'decisions' | 'actions'
const SECTIONS: { id: Section; label: string }[] = [
  { id: 'agenda', label: 'Agenda' },
  { id: 'notes', label: 'Notes' },
  { id: 'decisions', label: 'Decisions' },
  { id: 'actions', label: 'Actions' },
]

const BACK = 'inline-flex min-h-11 items-center gap-1 rounded-md text-sm font-medium text-ink-secondary hover:text-ink sm:min-h-8'

function BackLink() {
  return (
    <Link to="/bookings" className={BACK}>
      <Icon name="chevron-left" />
      My Bookings
    </Link>
  )
}

/** The same screen for a booking that is not mine and one that does not exist. */
function NotAvailable() {
  return (
    <div className="mx-auto max-w-md py-16 text-center">
      <h1 className="text-xl font-semibold">This meeting workspace isn’t available</h1>
      <p className="mt-2 text-ink-secondary">It may not exist, or it belongs to a booking that isn’t yours.</p>
      <Link
        to="/bookings"
        className="mt-5 inline-flex h-11 items-center rounded-md bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-strong sm:h-9"
      >
        Go to My Bookings
      </Link>
    </div>
  )
}

function Loading({ slow }: { slow: boolean }) {
  return (
    <div>
      <BackLink />
      <p role="status" className="mt-2 text-muted">
        Loading the meeting workspace…
      </p>
      {slow && <p className="mt-1 text-sm text-muted">{SLOW_NOTICE}</p>}
      <div aria-hidden="true" className="mt-6 grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        {[0, 1].map((column) => (
          <div key={column} className="space-y-5">
            {[0, 1].map((panel) => (
              <div key={panel} className="space-y-3 rounded-xl border border-line bg-surface p-5">
                <span className="block h-3 w-1/3 rounded bg-booked motion-safe:animate-pulse" />
                <span className="block h-3 rounded bg-booked motion-safe:animate-pulse" />
                <span className="block h-3 w-4/5 rounded bg-booked motion-safe:animate-pulse" />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

function meetingState(workspace: Workspace, now: number): { label: string; style: string } {
  const { status, start_at, end_at } = workspace.booking
  if (status === 'cancelled') return { label: 'Cancelled', style: 'border-line bg-canvas text-ink-secondary' }
  if (Date.parse(end_at) <= now) return { label: 'Ended', style: 'border-line-strong bg-surface text-ink-secondary' }
  if (Date.parse(start_at) <= now) return { label: 'Happening now', style: 'border-success/30 bg-success-soft text-success' }
  return { label: 'Upcoming', style: 'border-accent/30 bg-accent-soft text-accent' }
}

function CopySummary({ workspace, me, className = '' }: { workspace: Workspace; me: Employee; className?: string }) {
  const [result, setResult] = useState<'copied' | 'failed' | null>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(summaryText(workspace, me))
      setResult('copied')
    } catch {
      setResult('failed')
    }
    setTimeout(() => setResult(null), 4_000)
  }
  return (
    <span className={`flex flex-col items-stretch gap-1 sm:items-end ${className}`}>
      <Button onClick={() => void copy()}>Copy summary</Button>
      <span role="status" className="text-xs text-muted">
        {result === 'copied' && 'Decisions and action items copied.'}
        {result === 'failed' && 'Could not copy. Your browser did not allow it.'}
      </span>
    </span>
  )
}

function LoadedWorkspace({ bookingId, workspace, me }: { bookingId: string; workspace: Workspace; me: Employee }) {
  const now = useNow()
  const phone = useMediaQuery(PHONE_QUERY)
  const { booking, editable } = workspace
  const started = Date.parse(booking.start_at) <= now
  const empty =
    !workspace.notes && workspace.agenda.length + workspace.decisions.length + workspace.actions.length === 0
  // Where writing starts: the agenda before the meeting, the notes once it has begun.
  const [section, setSection] = useState<Section>(started ? 'notes' : 'agenda')
  const [focusOn] = useState<Section | null>(editable && empty ? (started ? 'notes' : 'agenda') : null)
  const notes = useNotesAutosave(bookingId, workspace, me.id)
  const state = meetingState(workspace, now)
  const assignee = { id: me.id, name: me.full_name }

  // Ctrl+S / Cmd+S saves the notes now, wherever the cursor is, instead of the browser's "save page".
  const { save } = notes
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 's') {
        event.preventDefault()
        void save(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [save])

  // Closing or reloading the tab with unsaved notes: the browser asks first.
  const { unsaved } = notes
  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  // Moving elsewhere in Atrium with unsaved notes: the move is held, the notes are
  // saved, and only then does it continue. If they cannot be saved, the employee decides.
  // Being sent to the sign-in page (the session ended) is never held: nothing could be saved.
  const unsavedNow = useRef(unsaved)
  useEffect(() => {
    unsavedNow.current = unsaved
  }, [unsaved])
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      unsavedNow.current && nextLocation.pathname !== currentLocation.pathname && nextLocation.pathname !== '/login',
  )
  const [cannotSave, setCannotSave] = useState(false)
  const handling = useRef(false)
  const { flush } = notes
  useEffect(() => {
    if (blocker.state !== 'blocked' || handling.current) return
    handling.current = true
    void flush().then((ok) => {
      handling.current = false
      if (ok) blocker.proceed()
      else setCannotSave(true)
    })
  }, [blocker, flush])

  const shown = (id: Section) => !phone || section === id
  const counts: Record<Section, number | null> = {
    agenda: workspace.agenda.length,
    notes: null,
    decisions: workspace.decisions.length,
    actions: workspace.actions.length,
  }

  return (
    <div>
      <BackLink />
      <div className="mt-1 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight break-words">{booking.title}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ink-secondary">
            <span>{formatDay(officeDay(booking.start_at))}</span>
            <span>{formatTimeRange(booking.start_at, booking.end_at)}</span>
            <span>{booking.room_name}</span>
            <span
              className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${state.style}`}
            >
              {state.label}
            </span>
          </p>
        </div>
        <CopySummary workspace={workspace} me={me} className="hidden sm:flex" />
      </div>
      <p className="mt-3 flex items-start gap-2 text-sm text-ink-secondary">
        <Icon name="lock" className="mt-0.5 shrink-0" />
        Only you can see this workspace. Someone you assign an action to sees that action only.
      </p>
      {!editable && (
        <Alert tone="info" className="mt-4">
          This booking was cancelled. The workspace is kept; you can still update action items.
        </Alert>
      )}

      {phone && (
        <div
          role="group"
          aria-label="Sections"
          className="sticky top-14 z-10 -mx-4 mt-4 flex gap-1 border-b border-line bg-canvas px-4 py-2 [@media(max-height:560px)]:static"
        >
          {SECTIONS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={section === item.id}
              onClick={() => setSection(item.id)}
              className={`flex h-11 min-w-0 flex-1 items-center justify-center gap-1 rounded-md border px-1 text-sm font-semibold whitespace-nowrap ${
                section === item.id ? 'border-line bg-surface text-ink' : 'border-transparent text-ink-secondary'
              }`}
            >
              {item.label}
              {/* On the narrowest phones (320px) four names and their counts do not fit: the counts go. */}
              {counts[item.id] !== null && (
                <span className="font-normal text-muted max-[359px]:hidden">{counts[item.id]}</span>
              )}
              {item.id === 'notes' && notes.unsaved && (
                <span className="font-normal text-muted" data-notes-unsaved>
                  {notes.status === 'saving' ? '(saving)' : notes.status === 'dirty' ? '(unsaved)' : '(not saved)'}
                </span>
              )}
            </button>
          ))}
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] lg:items-start">
        <div className="space-y-5">
          {shown('agenda') && (
            <AgendaPanel
              bookingId={bookingId}
              items={workspace.agenda}
              editable={editable}
              autoFocus={focusOn === 'agenda'}
            />
          )}
          {/* Kept mounted on a phone while another section shows: the notes field holds unsaved text. */}
          <div hidden={!shown('notes')}>
            <NotesPanel notes={notes} editable={editable} autoFocus={focusOn === 'notes'} />
          </div>
        </div>
        <div className="space-y-5">
          {shown('decisions') && <DecisionsPanel bookingId={bookingId} items={workspace.decisions} editable={editable} />}
          {shown('actions') && (
            <ActionsPanel bookingId={bookingId} items={workspace.actions} editable={editable} me={assignee} />
          )}
        </div>
      </div>
      <CopySummary workspace={workspace} me={me} className="mt-6 sm:hidden" />

      {cannotSave && (
        <Dialog
          title="Your notes are not saved"
          onClose={() => {
            setCannotSave(false)
            blocker.reset?.()
          }}
        >
          <p className="text-ink-secondary">
            {notes.status === 'conflict'
              ? 'These notes were changed in another tab or on another device, so yours were not saved over them. Stay to choose which version to keep.'
              : 'The notes you typed could not be saved. If you leave now, the unsaved text will be lost.'}
          </p>
          <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              variant="danger-outline"
              className="w-full sm:w-auto"
              onClick={() => {
                setCannotSave(false)
                notes.discard()
                blocker.proceed?.()
              }}
            >
              Leave without saving
            </Button>
            <Button
              variant="primary"
              autoFocus
              className="w-full sm:w-auto"
              onClick={() => {
                setCannotSave(false)
                blocker.reset?.()
                if (notes.status === 'failed') void notes.retry()
              }}
            >
              Stay on this page
            </Button>
          </div>
        </Dialog>
      )}
    </div>
  )
}

/**
 * The private workspace of one of my bookings: agenda, notes, decisions and action
 * items. The server gives it to the booker alone; for anyone else, and for a booking
 * that does not exist, this page shows the same "not available" screen.
 */
export function MeetingWorkspacePage() {
  const { bookingId = '' } = useParams()
  const session = useSession()
  const workspace = useWorkspace(bookingId)
  const slow = useSlowNotice(workspace.isPending)

  useEffect(() => {
    const title = workspace.data?.booking.title
    if (title) document.title = `${title} · Meeting · Atrium`
  }, [workspace.data?.booking.title])

  if (workspace.isPending) return <Loading slow={slow} />
  if (workspace.isError) {
    const error = workspace.error
    if (error instanceof ApiError && (error.kind === 'not_found' || error.kind === 'invalid')) return <NotAvailable />
    return (
      <div>
        <BackLink />
        <Alert
          tone="error"
          className="mt-3"
          action={
            <Button size="sm" onClick={() => void workspace.refetch()} disabled={workspace.isFetching}>
              Try again
            </Button>
          }
        >
          The meeting workspace could not be loaded. {errorMessage(error)}
        </Alert>
      </div>
    )
  }
  if (!session.data) return null
  // Keyed by booking: moving from one workspace to another starts with a clean notes field.
  return <LoadedWorkspace key={bookingId} bookingId={bookingId} workspace={workspace.data} me={session.data} />
}
