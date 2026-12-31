import { useEffect, useId, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { isSearchable, isTooManySearches, useEmployeeSearch } from '../../api/meetings'
import type { EmployeeMatch } from '../../api/types'
import { Button } from '../ui/Button'
import { INPUT } from './parts'

/** How long typing must pause before the server is asked. A courtesy, not a protection. */
export const SEARCH_PAUSE_MS = 300

export interface Assignee {
  id: string
  name: string
}

/**
 * Chooses who owns an action item by searching names: type two letters, pick from at
 * most eight. "Me" is offered without searching. The server answers with names only;
 * there is nothing here to browse.
 */
export function AssigneePicker({
  value,
  onChange,
  me,
  label = 'Owner',
}: {
  value: Assignee | null
  onChange: (value: Assignee | null) => void
  me: Assignee
  label?: string
}) {
  const id = useId()
  const [typed, setTyped] = useState('')
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const chosen = useRef<HTMLDivElement>(null)
  const search = useEmployeeSearch(query)

  useEffect(() => {
    const timer = setTimeout(() => setQuery(typed), SEARCH_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [typed])

  const waiting = isSearchable(typed) && (typed !== query || search.isPending) && !search.isError
  const found: EmployeeMatch[] = isSearchable(typed) && typed === query ? (search.data ?? []) : []
  const options: Assignee[] = isSearchable(typed)
    ? found.map((match) => (match.id === me.id ? { id: me.id, name: `${match.name} (me)` } : match))
    : [{ id: me.id, name: 'Me' }]

  let message: string | null = null
  if (!isSearchable(typed)) message = 'Type two letters of a name to find someone else.'
  else if (search.isError && typed === query) {
    message = isTooManySearches(search.error)
      ? 'Too many searches. Try again in a few minutes.'
      : `Could not search. ${errorMessage(search.error)}`
  } else if (waiting) message = 'Searching…'
  else if (found.length === 0) message = 'No active employee matches.'

  const choose = (option: Assignee) => {
    onChange({ id: option.id, name: option.id === me.id ? me.name : option.name })
    setTyped('')
    setOpen(false)
    // The field is replaced by the chosen name: keep the keyboard's place, on "Change".
    setTimeout(() => chosen.current?.querySelector('button')?.focus(), 0)
  }

  if (value) {
    return (
      <div>
        <span id={`${id}-label`} className="mb-1 block text-sm font-medium">
          {label}
        </span>
        <div
          ref={chosen}
          className="flex min-h-11 items-center justify-between gap-2 rounded-md border border-line bg-surface-sunken pr-1 pl-3 sm:min-h-10"
        >
          <span aria-labelledby={`${id}-label`} className="min-w-0 truncate">
            {value.id === me.id ? 'Me' : value.name}
          </span>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              onChange(null)
              // The field replaces this row; put the cursor in it.
              setTimeout(() => input.current?.focus(), 0)
            }}
            aria-label={`Change owner, currently ${value.id === me.id ? 'me' : value.name}`}
          >
            Change
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div
      className="relative"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
      }}
    >
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {label} <span className="font-normal text-muted">(optional)</span>
      </label>
      <input
        id={id}
        ref={input}
        role="combobox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={open && options[active] ? `${id}-option-${active}` : undefined}
        autoComplete="off"
        placeholder="Type a name"
        value={typed}
        maxLength={60}
        onFocus={() => setOpen(true)}
        onChange={(event) => {
          setTyped(event.target.value)
          setActive(0)
          setOpen(true)
        }}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            setOpen(true)
            setActive((index) => Math.min(index + 1, Math.max(options.length - 1, 0)))
          } else if (event.key === 'ArrowUp') {
            event.preventDefault()
            setActive((index) => Math.max(index - 1, 0))
          } else if (event.key === 'Enter' && open && options[active]) {
            event.preventDefault()
            choose(options[active])
          } else if (event.key === 'Escape' && open) {
            event.stopPropagation()
            setOpen(false)
          }
        }}
        className={INPUT}
      />
      {/* The list sits in the flow of the page, not floating over it: a floating list was
          cut off by the panel edge and hid the button below. */}
      {open && (
        <div className="mt-1 rounded-lg border border-line bg-surface p-1 shadow-sm">
          <ul id={`${id}-list`} role="listbox" aria-label="People">
            {options.map((option, index) => (
              <li
                key={option.id}
                id={`${id}-option-${index}`}
                role="option"
                aria-selected={index === active}
                // mousedown, not click: the field must not lose focus (and close the list) first.
                onMouseDown={(event) => {
                  event.preventDefault()
                  choose(option)
                }}
                onMouseEnter={() => setActive(index)}
                className={`flex min-h-11 cursor-pointer items-center rounded-md px-3 sm:min-h-9 ${
                  index === active ? 'bg-accent-soft' : ''
                }`}
              >
                {option.name}
              </li>
            ))}
          </ul>
          {message && (
            <p role="status" className="px-3 py-2 text-xs text-muted">
              {message}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

/** What assigning shares, said where the choice is made. */
export function SharingNotice({ assignee, previous }: { assignee: Assignee | null; previous?: Assignee | null }) {
  const losing = previous && previous.id !== assignee?.id ? previous : null
  if (!assignee && !losing) return null
  return (
    <p className="rounded-md bg-info-soft px-3 py-2 text-xs text-info" data-sharing-notice>
      {assignee && (
        <>
          <strong className="font-semibold">{assignee.name}</strong> will see this action and the meeting’s title,
          date, room and your name. Nothing else from this workspace.{' '}
        </>
      )}
      {losing && (
        <>
          <strong className="font-semibold">{losing.name}</strong> will no longer see it.
        </>
      )}
    </p>
  )
}
