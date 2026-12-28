// SHRI_HEALTH data layer: the staff Messages screen (Anand 8138423043; #475, #476, #846 on main).
// listInboxItems (view `assigned`: mine and my roles' queues) for patients' portal messages
// (`patient-message`) and nurse instructions (`nurse-communication`, D135), still open.
// getInboxItem reads one with its thread; replyToInboxItem answers (toPatient true reaches the
// patient's portal thread, false stays among staff); completeInboxItem closes a patient message,
// which closes the portal thread. A nurse instruction is completed on the visit's Orders screen
// (completeNurseCommunication), not here. Generated client only; no sample data.
import { ApiError } from '../../src/api/client'
import { completeInboxItem, getInboxItem, listInboxItems, replyToInboxItem } from '../../src/api/generated/endpoints/inbox/inbox'
import type { InboxItem, InboxItemList } from '../../src/api/generated/model'

/** The screen and its rail item are off unless the build sets VITE_FEATURE_STAFF_MESSAGES=on. */
export function staffMessagesOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_STAFF_MESSAGES === 'on'
}

export const PATIENT_MESSAGE = 'patient-message'
export const NURSE_INSTRUCTION = 'nurse-communication'
const KINDS = [PATIENT_MESSAGE, NURSE_INSTRUCTION]
const OPEN = ['open', 'in-progress', 'on-hold'] as const

export const MAX_REPLY = 4000

/** The open patient messages and nurse instructions for me and my roles, every page (up to 10 of 100), oldest first. */
export async function loadMessages(): Promise<InboxItem[]> {
  const all: InboxItem[] = []
  let cursor: string | undefined
  for (let page = 0; page < 10; page += 1) {
    const res = await listInboxItems({ view: 'assigned', itemType: KINDS, status: [...OPEN], limit: 100, ...(cursor ? { cursor } : {}) })
    const data = res.data as InboxItemList
    all.push(...data.items)
    cursor = data.nextCursor ?? undefined
    if (!cursor) break
  }
  return all.filter((i) => KINDS.includes(i.itemType)).sort((a, b) => a.createdAt.localeCompare(b.createdAt))
}

/** One item with its thread. A failed read throws the ApiError. */
export async function loadMessage(id: string): Promise<InboxItem> {
  return (await getInboxItem(id)).data as InboxItem
}

export function patientNameOf(item: InboxItem): string | undefined {
  const n = item.patient?.name
  if (item.restricted || !n) return undefined
  return [...(n.given ?? []), n.family].filter(Boolean).join(' ') || undefined
}

/** What reading came to. */
export type ReadProblem = 'forbidden' | 'restricted' | 'not-found' | 'rate-limited' | 'error'

export function readProblem(err: unknown): ReadProblem {
  if (!(err instanceof ApiError)) return 'error'
  if (err.status === 403) return err.code === 'break-glass-required' ? 'restricted' : 'forbidden'
  if (err.status === 404) return 'not-found'
  if (err.status === 429) return 'rate-limited'
  return 'error'
}

/** An action's outcome, one per answer the screen handles. */
export type ActionOutcome = { kind: 'done' } | { kind: 'restricted' } | { kind: 'forbidden' } | { kind: 'not-found' } | { kind: 'conflict' } | { kind: 'invalid' } | { kind: 'rate-limited' } | { kind: 'error' }

export function actionOutcome(err: unknown): Exclude<ActionOutcome, { kind: 'done' }> {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  switch (err.status) {
    case 403:
      return err.code === 'break-glass-required' ? { kind: 'restricted' } : { kind: 'forbidden' }
    case 404:
      return { kind: 'not-found' }
    case 409:
      return { kind: 'conflict' }
    case 422:
      return { kind: 'invalid' }
    case 429:
      return { kind: 'rate-limited' }
    default:
      return { kind: 'error' }
  }
}

/**
 * Sends a reply: to the patient (their portal thread) or a note among staff. `idempotencyKey` is one
 * per reply typed, and the same one on a retry of that reply (API_STANDARDS §10).
 */
export async function sendReply(id: string, text: string, toPatient: boolean, idempotencyKey: string): Promise<ActionOutcome> {
  try {
    await replyToInboxItem(id, { text: text.trim(), toPatient }, { 'Idempotency-Key': idempotencyKey })
    return { kind: 'done' }
  } catch (err) {
    return actionOutcome(err)
  }
}

/** Closes a patient message (and its portal thread). */
export async function markDone(id: string): Promise<ActionOutcome> {
  try {
    await completeInboxItem(id, {})
    return { kind: 'done' }
  } catch (err) {
    return actionOutcome(err)
  }
}

/** Whether a failed reply may be sent again with the same key: only when the server never answered or failed itself. */
export function keepsKey(outcome: Exclude<ActionOutcome, { kind: 'done' }>): boolean {
  return outcome.kind === 'error' || outcome.kind === 'rate-limited'
}
