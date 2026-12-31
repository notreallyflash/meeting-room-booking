import type { Employee, Workspace } from '../api/types'
import { describeDue } from './dueDate'
import { formatDay, officeDay, today } from './time'

/** Decisions and action items as plain text, for the booker to paste where they choose. */
export function summaryText(workspace: Workspace, me: Employee): string {
  const { booking } = workspace
  const lines = [`${booking.title}: ${formatDay(officeDay(booking.start_at))}, ${booking.room_name}`, '', 'Decisions']
  lines.push(...(workspace.decisions.length ? workspace.decisions.map((item) => `- ${item.text}`) : ['- None recorded']))
  lines.push('', 'Action items')
  if (workspace.actions.length === 0) lines.push('- None')
  for (const item of workspace.actions) {
    const owner = item.assignee ? (item.assignee.id === me.id ? me.full_name : item.assignee.name) : 'Unassigned'
    const due = describeDue(item.due_on, today(), false)
    const state = item.state === 'done' ? ' (done)' : item.state === 'dropped' ? ' (won’t do)' : ''
    lines.push(`- ${item.text}: ${owner}${due ? `, ${due.text.toLowerCase()}` : ''}${state}`)
  }
  return lines.join('\n')
}
