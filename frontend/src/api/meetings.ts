/**
 * Meeting Workspace requests. The workspace of a booking is private to its booker; an
 * action item's assignee reaches that item through the /action-items routes only.
 *
 * Everything here lives in the same in-memory query cache as the rest of the app,
 * which is emptied whenever the signed-in employee changes (queryClient.ts). Nothing
 * is written to browser storage.
 */
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { BOOKINGS_KEY } from './bookings'
import { ApiError, apiRequest, retryRead, retryReadDelay } from './client'
import type {
  AssignedAction,
  DelegatedAction,
  EmployeeMatch,
  ItemKind,
  ItemState,
  MeetingItem,
  NotesSaved,
  Workspace,
} from './types'

export const WORKSPACE_KEY = 'workspace'
export const ACTIONS_KEY = 'action-items'
export const EMPLOYEE_SEARCH_KEY = 'employee-search'

export const NOTES_MAX_LENGTH = 20_000
export const ITEM_TEXT_MAX_LENGTH = 500
/** The fewest letters or digits a name search needs, as on the server. */
export const SEARCH_MIN_CHARACTERS = 2

const LIST: Record<ItemKind, 'agenda' | 'decisions' | 'actions'> = {
  agenda: 'agenda',
  decision: 'decisions',
  action: 'actions',
}

export function workspaceKey(bookingId: string) {
  return [WORKSPACE_KEY, bookingId] as const
}

/** A new item's id is chosen here, so sending its creation twice makes one item. */
export function newItemId(): string {
  return crypto.randomUUID()
}

export function useWorkspace(bookingId: string) {
  return useQuery({
    queryKey: workspaceKey(bookingId),
    queryFn: () => apiRequest<Workspace>(`/bookings/${bookingId}/workspace`),
    retry: retryRead,
    retryDelay: retryReadDelay,
  })
}

/** Change the cached workspace, if it is loaded. */
export function patchWorkspace(
  queryClient: QueryClient,
  bookingId: string,
  change: (workspace: Workspace) => Workspace,
) {
  queryClient.setQueryData<Workspace>(workspaceKey(bookingId), (current) => (current ? change(current) : current))
}

function putItem(workspace: Workspace, item: MeetingItem): Workspace {
  const list = LIST[item.kind]
  const items = workspace[list]
  const exists = items.some((other) => other.id === item.id)
  return { ...workspace, [list]: exists ? items.map((other) => (other.id === item.id ? item : other)) : [...items, item] }
}

/** Lists elsewhere that a workspace change can make out of date. */
function refreshAround(queryClient: QueryClient, kind?: ItemKind) {
  // The "has notes" mark on My Bookings and in the booking dialog.
  void queryClient.invalidateQueries({ queryKey: [BOOKINGS_KEY] })
  if (kind === undefined || kind === 'action') void queryClient.invalidateQueries({ queryKey: [ACTIONS_KEY] })
}

/** Browsers cap the bodies of keepalive requests at 64 KiB in all; stay well under it. */
const KEEPALIVE_MAX_CHARACTERS = 10_000

export function saveNotes(bookingId: string, notes: string, baseVersion: number, whileLeaving = false) {
  return apiRequest<NotesSaved>(`/bookings/${bookingId}/workspace/notes`, {
    method: 'PUT',
    body: { notes, base_version: baseVersion },
    // A save started as the tab is hidden or closed is allowed to finish.
    keepalive: whileLeaving && notes.length <= KEEPALIVE_MAX_CHARACTERS,
  })
}

export interface NewItem {
  id: string
  kind: ItemKind
  text: string
  assignee_id?: string | null
  due_on?: string | null
}

export function useCreateItem(bookingId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (item: NewItem) =>
      apiRequest<MeetingItem>(`/bookings/${bookingId}/workspace/items`, { method: 'POST', body: item }),
    onSuccess: (item) => {
      patchWorkspace(queryClient, bookingId, (workspace) => putItem(workspace, item))
      refreshAround(queryClient, item.kind)
    },
  })
}

export interface ItemChange {
  id: string
  text?: string
  state?: ItemState
  assignee_id?: string | null
  due_on?: string | null
}

export function useUpdateItem(bookingId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...change }: ItemChange) =>
      apiRequest<MeetingItem>(`/bookings/${bookingId}/workspace/items/${id}`, { method: 'PATCH', body: change }),
    onSuccess: (item) => {
      patchWorkspace(queryClient, bookingId, (workspace) => putItem(workspace, item))
      refreshAround(queryClient, item.kind)
    },
  })
}

export function useDeleteItem(bookingId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (item: MeetingItem) =>
      apiRequest<void>(`/bookings/${bookingId}/workspace/items/${item.id}`, { method: 'DELETE' }),
    onSuccess: (_nothing, item) => {
      patchWorkspace(queryClient, bookingId, (workspace) => ({
        ...workspace,
        [LIST[item.kind]]: workspace[LIST[item.kind]].filter((other) => other.id !== item.id),
      }))
      refreshAround(queryClient, item.kind)
    },
  })
}

/** Shows the new order at once; if the server refuses it, the real order is loaded again. */
export function useReorderAgenda(bookingId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) =>
      apiRequest<void>(`/bookings/${bookingId}/workspace/agenda-order`, { method: 'PUT', body: { ids } }),
    onMutate: (ids) => {
      patchWorkspace(queryClient, bookingId, (workspace) => ({
        ...workspace,
        agenda: ids.flatMap((id) => workspace.agenda.filter((item) => item.id === id)),
      }))
    },
    onError: () => queryClient.invalidateQueries({ queryKey: workspaceKey(bookingId) }),
  })
}

export function useAssignedToMe() {
  return useQuery({
    queryKey: [ACTIONS_KEY, 'to-me'],
    queryFn: () => apiRequest<AssignedAction[]>('/action-items/assigned-to-me'),
    retry: retryRead,
    retryDelay: retryReadDelay,
  })
}

export function useAssignedByMe(enabled = true) {
  return useQuery({
    queryKey: [ACTIONS_KEY, 'by-me'],
    queryFn: () => apiRequest<DelegatedAction[]>('/action-items/assigned-by-me'),
    enabled,
    retry: retryRead,
    retryDelay: retryReadDelay,
  })
}

/** Mark an action item assigned to me done, or open again. */
export function useSetMyActionStatus() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, state }: { id: string; state: 'open' | 'done' }) =>
      apiRequest<AssignedAction>(`/action-items/${id}/status`, { method: 'PATCH', body: { state } }),
    onSuccess: (action) => {
      queryClient.setQueryData<AssignedAction[]>([ACTIONS_KEY, 'to-me'], (list) =>
        list?.map((other) => (other.id === action.id ? action : other)),
      )
      // If the item is in one of my own workspaces, that copy is now out of date.
      if (action.booking_id) void queryClient.invalidateQueries({ queryKey: workspaceKey(action.booking_id) })
    },
    // 404: reassigned or deleted meanwhile. 409: closed by its booker. Show what is true now.
    onError: () => queryClient.invalidateQueries({ queryKey: [ACTIONS_KEY, 'to-me'] }),
  })
}

/** Whether a query says enough to search for, by the server's own rule. */
export function isSearchable(query: string): boolean {
  return (query.match(/[\p{L}\p{N}]/gu) ?? []).length >= SEARCH_MIN_CHARACTERS
}

/**
 * Employees whose name has a word starting with the query: at most eight, id and name.
 * The server limits how often one employee may search; an answer is kept for five
 * minutes so that typing the same letters again costs nothing.
 */
export function useEmployeeSearch(query: string) {
  const q = query.trim().replace(/\s+/g, ' ')
  return useQuery({
    queryKey: [EMPLOYEE_SEARCH_KEY, q.toLowerCase()],
    queryFn: () => apiRequest<EmployeeMatch[]>(`/employees/search?q=${encodeURIComponent(q)}`),
    enabled: isSearchable(q),
    staleTime: 5 * 60_000,
    retry: false,
  })
}

export function isTooManySearches(error: unknown): boolean {
  return error instanceof ApiError && error.status === 429
}
