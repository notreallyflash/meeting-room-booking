import { formatDay } from './time'

/** 'Thursday 14 January': the weekday, day and month of an office date, without the year. */
function dayAndMonth(day: string): string {
  return formatDay(day).replace(/ \d{4}$/, '')
}

/**
 * A due date in words, for an action item. Overdue is said in the text itself
 * ("Overdue since ..."), never by colour alone, and only while the item is still open.
 */
export function describeDue(
  dueOn: string | null,
  todayDay: string,
  open: boolean,
): { text: string; overdue: boolean } | null {
  if (!dueOn) return null
  if (open && dueOn < todayDay) return { text: `Overdue since ${dayAndMonth(dueOn)}`, overdue: true }
  if (open && dueOn === todayDay) return { text: 'Due today', overdue: false }
  return { text: `Due ${dayAndMonth(dueOn)}`, overdue: false }
}
