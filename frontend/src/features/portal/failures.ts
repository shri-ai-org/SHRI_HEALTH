import { newIdempotencyKey } from '../../api/client'
import { fieldErrorMessage, fieldKey, type Problem } from '../../design-system'

/*
 * What a patient reads when a request is refused or fails. Every failure says what happened in plain
 * words and what to do next, and points at a field only when the server named one the form has.
 */

export interface FieldIssue {
  fieldId: string
  message: string
}

/**
 * The form field behind each JSON pointer (or path/query name) the server can name, with the words
 * for it: one message, or one per field error code. A pointer also matches the ones below it
 * (`/changes/address` covers `/changes/address/postalCode`); the longest match wins.
 */
export type FieldMap = Record<string, { fieldId: string; message?: string | Partial<Record<string, string>> }>

function lookUp(key: string, map: FieldMap): FieldMap[string] | undefined {
  const hit = Object.keys(map)
    .filter((k) => key === k || key.startsWith(`${k}/`))
    .sort((a, b) => b.length - a.length)[0]
  return hit === undefined ? undefined : map[hit]
}

/** The fields the server named that this form has, one message each. Empty when it named none. */
export function fieldIssues(problem: Problem, map: FieldMap): FieldIssue[] {
  const out: FieldIssue[] = []
  for (const e of problem.errors ?? []) {
    const field = lookUp(fieldKey(e), map)
    if (!field || out.some((x) => x.fieldId === field.fieldId)) continue
    const words = typeof field.message === 'string' ? field.message : field.message?.[e.code]
    out.push({ fieldId: field.fieldId, message: words ?? fieldErrorMessage(e.code) })
  }
  return out
}

/** The reason and the next step, for a failure no field explains. Never mentions highlighted fields. */
export function failureText(problem: Problem): string {
  switch (problem.code) {
    case 'csrf-check-failed':
      return 'This page needs a refresh. Reload it, then try again.'
    case 'idempotency-request-in-progress':
      return 'Your request is still being sent. Wait a moment, then try again.'
    case 'feature-disabled':
      return "Your clinic doesn't offer this online. Please call the clinic."
  }
  if (problem.status === 0) return "We couldn't reach your clinic's system. Check your internet connection, then try again."
  if (problem.status === 401) return 'You were signed out. Sign in again to continue.'
  if (problem.status === 403) return "This can't be done online with your account. Please call the clinic."
  if (problem.status === 404) return "We couldn't find this anymore. Go back to see what's current, or call the clinic."
  if (problem.status === 409 || problem.status === 412) return 'This changed while you were working. Reload the page to see the latest, then try again.'
  if (problem.status === 413) return 'This is too large to send. Make it smaller, then try again.'
  if (problem.status === 429) return 'Too many tries. Wait a few minutes, then try again.'
  if (problem.status >= 500) return 'Something went wrong on our side. Try again in a few minutes, or call the clinic.'
  return "This couldn't be accepted. Check what you entered and try again, or call the clinic."
}

/**
 * Whether a retry is the same request (and so keeps its Idempotency-Key): only when the server may
 * not have answered it for good. After any other refusal the stored answer would come back, even
 * once the patient has fixed the cause, so the next try needs a new key.
 */
export function keepsKey(problem: Problem): boolean {
  return problem.status === 0 || problem.status >= 500 || problem.status === 429 || problem.code === 'idempotency-request-in-progress'
}

/**
 * The Idempotency-Key for a form's sends: the same one while the same request is retried, a new one
 * once the patient changes what they send (a changed body under an old key is refused) or the server
 * has answered for good.
 */
export class RequestKey {
  private current: { key: string; body: string } | null = null

  for(body: unknown): string {
    const text = JSON.stringify(body)
    if (this.current?.body !== text) this.current = { key: newIdempotencyKey(), body: text }
    return this.current.key
  }

  /** After a send: kept only when the same request may be sent again. */
  settle(problem?: Problem): void {
    if (!problem || !keepsKey(problem)) this.current = null
  }
}

/**
 * Moves focus to a field and scrolls it to the middle. Two frames on: the first may come before the
 * screen has drawn the message and the error summary has taken focus, as it does for each new list.
 */
export function focusField(fieldId: string): void {
  const go = () => {
    const el = document.getElementById(fieldId)
    if (!el) return
    el.focus({ preventScroll: true })
    el.scrollIntoView?.({ block: 'center' })
  }
  requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(go)))
}
