import { useQueryClient } from '@tanstack/react-query'
import { formatTime } from '../../lib/time'
import { useCallback, useEffect, useRef, useState } from 'react'
import { BOOKINGS_KEY } from '../../api/bookings'
import { ApiError, apiRequest, errorMessage } from '../../api/client'
import { patchWorkspace, saveNotes, workspaceKey } from '../../api/meetings'
import type { Workspace } from '../../api/types'

/** How long after the last keystroke the notes are saved. */
export const AUTOSAVE_DELAY_MS = 1_500
/** Waits before a failed save is tried again by itself; after the last one, only on request. */
export const RETRY_DELAYS_MS = [5_000, 15_000, 30_000]

/**
 * saved: the server holds exactly what is in the field.
 * dirty: typed since the last save. saving: a save is on its way.
 * failed: the last save did not succeed; the text is still in the field.
 * conflict: the notes were saved from another tab; the employee must choose.
 */
export type NotesStatus = 'saved' | 'dirty' | 'saving' | 'failed' | 'conflict'

type Outcome = 'saved' | 'more' | 'failed'

const CANCELLED_MESSAGE = 'This booking was cancelled, so its notes can no longer be changed.'

/**
 * The notes of a workspace, saved by themselves.
 *
 * The text typed lives only here, in memory. It leaves this hook in two ways: a save
 * the server confirmed, or the employee choosing to discard it. A failed save keeps
 * every character and is retried; a save over a stale version is refused by the
 * server and becomes a choice, never an overwrite. `unsaved` is true whenever leaving
 * the page would lose something, and `flush` saves now and reports whether it worked.
 */
export function useNotesAutosave(bookingId: string, workspace: Workspace) {
  const queryClient = useQueryClient()
  const [text, setText] = useState(workspace.notes)
  const [status, setStatus] = useState<NotesStatus>('saved')
  const [savedAt, setSavedAt] = useState(workspace.notes_saved_at)
  const [failure, setFailure] = useState<string | null>(null)
  const [other, setOther] = useState<{ notes: string; version: number } | null>(null)
  /** Said to screen readers when a save the employee asked for, or a recovery, succeeds. */
  const [announcement, setAnnouncement] = useState('')

  const typed = useRef(workspace.notes)
  const saved = useRef(workspace.notes)
  const version = useRef(workspace.notes_version)
  const inFlight = useRef<Promise<Outcome> | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const retries = useRef(0)
  const blocked = useRef(false) // conflict or cancelled: saving again by itself cannot help
  const alive = useRef(true)
  const saveRef = useRef<(announce?: boolean) => Promise<Outcome>>(() => Promise.resolve('saved'))

  const schedule = useCallback((delayMs: number) => {
    clearTimeout(timer.current)
    timer.current = setTimeout(() => void saveRef.current(), delayMs)
  }, [])

  const save = useCallback(
    (announce = false): Promise<Outcome> => {
      clearTimeout(timer.current)
      if (inFlight.current) return inFlight.current.then(() => saveRef.current(announce))
      const sending = typed.current
      if (sending === saved.current) {
        if (!blocked.current) setStatus('saved')
        return Promise.resolve('saved')
      }
      if (blocked.current) return Promise.resolve('failed')
      setStatus('saving')

      const confirmed = (notesVersion: number, at: string | null, wasFailing: boolean): Outcome => {
        const first = version.current === 0
        version.current = notesVersion
        saved.current = sending
        retries.current = 0
        patchWorkspace(queryClient, bookingId, (current) => ({
          ...current,
          notes: sending,
          notes_version: notesVersion,
          notes_saved_at: at,
        }))
        if (first) void queryClient.invalidateQueries({ queryKey: [BOOKINGS_KEY] })
        if (!alive.current) return 'saved'
        setSavedAt(at)
        setFailure(null)
        if (typed.current !== sending) {
          setStatus('dirty')
          schedule(AUTOSAVE_DELAY_MS)
          return 'more'
        }
        setStatus('saved')
        if (announce || wasFailing) setAnnouncement(`Notes saved at ${formatTime(new Date().toISOString())}`)
        return 'saved'
      }

      const attempt = (async (): Promise<Outcome> => {
        const wasFailing = retries.current > 0
        try {
          const answer = await saveNotes(bookingId, sending, version.current)
          return confirmed(answer.notes_version, answer.notes_saved_at, wasFailing)
        } catch (error) {
          if (error instanceof ApiError && error.status === 409) {
            // Either saved from somewhere else, or the booking was cancelled: look.
            try {
              const now = await apiRequest<Workspace>(`/bookings/${bookingId}/workspace`)
              if (!now.editable) {
                blocked.current = true
                queryClient.setQueryData(workspaceKey(bookingId), now)
                if (alive.current) {
                  setStatus('failed')
                  setFailure(CANCELLED_MESSAGE)
                }
                return 'failed'
              }
              if (now.notes === sending) return confirmed(now.notes_version, now.notes_saved_at, wasFailing)
              blocked.current = true
              if (alive.current) {
                setOther({ notes: now.notes, version: now.notes_version })
                setFailure(null)
                setStatus('conflict')
              }
              return 'failed'
            } catch {
              // Could not look: treated as an ordinary failure below, and tried again.
            }
          }
          if (alive.current) {
            setStatus('failed')
            setFailure(errorMessage(error))
            const delay = RETRY_DELAYS_MS[retries.current]
            retries.current += 1
            if (delay !== undefined) schedule(delay)
          }
          return 'failed'
        }
      })().finally(() => {
        inFlight.current = null
      })
      inFlight.current = attempt
      return attempt
    },
    [bookingId, queryClient, schedule],
  )
  useEffect(() => {
    saveRef.current = save
  }, [save])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      clearTimeout(timer.current)
    }
  }, [])

  // Notes saved elsewhere arrive with a refresh of the workspace. With nothing unsaved
  // here they simply replace what is shown; otherwise the next save reports the conflict.
  const { notes: serverNotes, notes_version: serverVersion, notes_saved_at: serverSavedAt } = workspace
  useEffect(() => {
    if (serverVersion === version.current || typed.current !== saved.current || inFlight.current) return
    version.current = serverVersion
    saved.current = serverNotes
    typed.current = serverNotes
    setText(serverNotes)
    setSavedAt(serverSavedAt)
  }, [serverNotes, serverVersion, serverSavedAt])

  const change = useCallback(
    (value: string) => {
      typed.current = value
      setText(value)
      if (blocked.current) return // a conflict stays on screen until it is resolved
      setStatus(value === saved.current ? 'saved' : 'dirty')
      if (value === saved.current) clearTimeout(timer.current)
      else schedule(AUTOSAVE_DELAY_MS)
    },
    [schedule],
  )

  /** Save now, and keep saving until nothing typed is left: true once the server has it all. */
  const flush = useCallback(async (): Promise<boolean> => {
    for (let round = 0; round < 5; round += 1) {
      const outcome = await save(true)
      if (outcome === 'saved') return true
      if (outcome === 'failed') return false
    }
    return false
  }, [save])

  /** After a conflict: save my text over the other version, which I have now seen. */
  const keepMine = useCallback(() => {
    if (!other) return
    version.current = other.version
    blocked.current = false
    setOther(null)
    return save(true)
  }, [other, save])

  /** After a conflict: drop my text and show the other version. */
  const loadOther = useCallback(() => {
    if (!other) return
    version.current = other.version
    saved.current = other.notes
    typed.current = other.notes
    blocked.current = false
    patchWorkspace(queryClient, bookingId, (current) => ({
      ...current,
      notes: other.notes,
      notes_version: other.version,
    }))
    setText(other.notes)
    setOther(null)
    setStatus('saved')
  }, [bookingId, other, queryClient])

  const retry = useCallback(() => {
    retries.current = 0
    return save(true)
  }, [save])

  return {
    text,
    status,
    savedAt,
    failure,
    other,
    announcement,
    unsaved: status !== 'saved',
    change,
    save,
    flush,
    retry,
    keepMine,
    loadOther,
  }
}

export type NotesAutosave = ReturnType<typeof useNotesAutosave>
