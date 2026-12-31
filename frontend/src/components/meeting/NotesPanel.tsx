import { useEffect, useLayoutEffect, useRef } from 'react'
import { NOTES_MAX_LENGTH } from '../../api/meetings'
import { formatTime } from '../../lib/time'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { SectionPanel } from './parts'
import type { NotesAutosave } from './useNotesAutosave'

/** Show the remaining room only when it is nearly used up. */
const COUNTER_FROM = NOTES_MAX_LENGTH * 0.9

function statusText(notes: NotesAutosave): string {
  switch (notes.status) {
    case 'saving':
      return 'Saving…'
    case 'dirty':
      return 'Unsaved changes'
    case 'failed':
    case 'conflict':
      return 'Not saved'
    default:
      return notes.savedAt ? `Saved at ${formatTime(notes.savedAt)}` : ''
  }
}

/**
 * The notes: one plain field that grows with its text and saves itself. There is no
 * Save button; the line beside the title always says where things stand, and a save
 * that fails says so here and keeps every character in the field.
 */
export function NotesPanel({
  notes,
  editable,
  autoFocus,
}: {
  notes: NotesAutosave
  editable: boolean
  autoFocus: boolean
}) {
  const field = useRef<HTMLTextAreaElement>(null)

  // Grow with the text instead of scrolling inside a small box.
  useLayoutEffect(() => {
    const element = field.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${element.scrollHeight}px`
  }, [notes.text])

  useEffect(() => {
    if (autoFocus) field.current?.focus()
  }, [autoFocus])

  return (
    <SectionPanel
      id="workspace-notes"
      title="Notes"
      aside={
        // Visible state. Routine autosaves are not read out; see the live region below.
        <span className="text-xs text-muted" data-notes-status={notes.status}>
          {editable ? statusText(notes) : ''}
        </span>
      }
    >
      {/* Said aloud only for a save that was asked for, and when saving works again. */}
      <span role="status" aria-live="polite" className="sr-only">
        {notes.announcement}
      </span>

      {notes.restored && (
        <Alert className="mt-2">
          These are the notes you had not saved when your session ended. They are being saved now.
        </Alert>
      )}

      {notes.failure && notes.status !== 'conflict' && (
        <Alert
          tone="error"
          className="mt-2"
          action={
            editable && (
              <Button size="sm" onClick={() => void notes.retry()} disabled={notes.status === 'saving'}>
                Try again
              </Button>
            )
          }
        >
          <strong className="font-semibold">Notes not saved.</strong> Your text is still here. {notes.failure}
        </Alert>
      )}

      {notes.status === 'conflict' && notes.other && (
        <div role="alert" className="mt-2 rounded-md border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-warning">
          <p>
            <strong className="font-semibold">These notes were changed in another tab or on another device.</strong>{' '}
            Your text is still here and has not been saved over the other version.
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => void notes.keepMine()}>
              Keep my version
            </Button>
            <Button size="sm" onClick={notes.loadOther}>
              Load the other version
            </Button>
          </div>
        </div>
      )}

      <textarea
        ref={field}
        aria-labelledby="workspace-notes"
        value={notes.text}
        readOnly={!editable}
        maxLength={NOTES_MAX_LENGTH}
        rows={12}
        placeholder={editable ? 'Write as the meeting goes. Notes save themselves.' : 'No notes were written.'}
        onChange={(event) => notes.change(event.target.value)}
        onBlur={() => void notes.save()}
        // 16px text: comfortable to write in, and iOS does not zoom the page on focus.
        // The app's ordinary focus outline is kept: the field must show when it has the keyboard.
        className="-mx-2 mt-2 block min-h-72 w-[calc(100%+1rem)] resize-none overflow-hidden rounded-md bg-transparent px-2 py-2 text-base leading-6 text-ink placeholder:text-muted"
      />
      {notes.text.length >= COUNTER_FROM && (
        <p className="mt-1 text-xs text-muted">
          {(NOTES_MAX_LENGTH - notes.text.length).toLocaleString('en')} characters left
        </p>
      )}
    </SectionPanel>
  )
}
