import { useCallback, useEffect, useState, type RefObject } from 'react'

function focusFirst(form: HTMLElement | null, prefer: 'field' | 'alert') {
  if (!form) return
  const field = form.querySelector<HTMLElement>('[aria-invalid="true"]:not(:disabled)')
  const alert = form.querySelector<HTMLElement>('[role="alert"]')
  const target = prefer === 'field' ? (field ?? alert) : (alert ?? field)
  target?.focus()
}

/**
 * Takes the employee to what went wrong after a form is submitted, so nobody is left on
 * the submit button wondering why nothing happened:
 *
 * - Call the returned function when the form's own checks fail. Once the errors are on
 *   screen, focus moves to the first invalid field. A screen reader then reads its label
 *   and its error (the field is described by it), and the browser scrolls it into view.
 * - Pass the error of a refused request as `failure`. Each new one moves focus to the
 *   form's error Alert, which scrolls it into view too: on a phone the alert is at the
 *   top of a dialog while the button that was pressed is pinned to the bottom.
 *
 * Field errors are deliberately not live regions: moving focus already announces them,
 * and announcing them twice is worse than once.
 */
export function useErrorFocus(form: RefObject<HTMLElement | null>, failure: unknown = null): () => void {
  const [invalidSubmits, setInvalidSubmits] = useState(0)

  // After the render that shows the errors, never before it.
  useEffect(() => {
    if (invalidSubmits > 0) focusFirst(form.current, 'field')
  }, [invalidSubmits, form])

  useEffect(() => {
    if (failure) focusFirst(form.current, 'alert')
  }, [failure, form])

  return useCallback(() => setInvalidSubmits((count) => count + 1), [])
}
