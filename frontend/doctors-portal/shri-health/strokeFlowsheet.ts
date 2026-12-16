// SHRI_HEALTH data layer: the stroke flowsheet panel (W8, #85 7758807707 and 7758984629; contract
// #668). The next neuro check (getNeuroChecks), saving an assessment (recordFlowsheetEntry), and
// setting or stopping the check interval (setNeuroChecks, stopNeuroChecks; MD and APP only).
// Generated client only. The NIHSS and GCS item lists are copied from the contract (#670).
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import {
  getNeuroChecks,
  listFlowsheetEntries,
  recordFlowsheetEntry,
  setNeuroChecks,
  stopNeuroChecks,
  verifyFlowsheetEntry,
} from '../../src/api/generated/endpoints/encounters/encounters'
import type { FlowsheetEntry, FlowsheetEntryList, FlowsheetItem, FlowsheetKind, FlowsheetWarning, FlowsheetNotTestable, NeuroCheckInterval, NeuroChecks } from '../../src/api/generated/model'

import { hasPermission, signedInUser } from './opd'
import { forget, read } from './resource'

/** One scored item: its code, its label, and the scores a tap can choose. */
export interface ScoreItem {
  code: string
  label: string
  options: { value: number; label: string }[]
  /** Whether "not testable" may be chosen for this item. */
  notTestable?: boolean
}

export interface FlowsheetDefinition {
  kind: FlowsheetKind
  title: string
  items: ScoreItem[]
}

/** Each score from the lowest to the highest, labelled by its number only (the contract gives no wording). */
const scores = (lowest: number, highest: number) => Array.from({ length: highest - lowest + 1 }, (_, i) => ({ value: lowest + i, label: `Score ${lowest + i}` }))

/**
 * The item lists, copied from the contract (#670, `FlowsheetItem`'s description in
 * contracts/openapi/modules/encounters.yaml): each item's LOINC code, its name as written there, and
 * its highest score; the GCS items' lowest to highest. The contract gives no lowest NIHSS score per
 * item, so the field's own minimum (`value`, minimum 0) is used. Not testable: all three GCS items;
 * of the NIHSS items only the four motor items, limb ataxia and dysarthria. Nothing here comes from
 * anywhere else.
 */
export const FLOWSHEET_DEFINITIONS: FlowsheetDefinition[] = [
  {
    kind: 'nihss',
    title: 'NIHSS',
    items: [
      { code: '70184-7', label: 'level of consciousness', options: scores(0, 3) },
      { code: '70185-4', label: 'LOC questions', options: scores(0, 2) },
      { code: '70186-2', label: 'LOC commands', options: scores(0, 2) },
      { code: '70187-0', label: 'best gaze', options: scores(0, 2) },
      { code: '70188-8', label: 'visual', options: scores(0, 3) },
      { code: '70189-6', label: 'facial palsy', options: scores(0, 3) },
      { code: '70190-4', label: 'motor left arm', options: scores(0, 4), notTestable: true },
      { code: '70967-5', label: 'motor right arm', options: scores(0, 4), notTestable: true },
      { code: '70191-2', label: 'motor left leg', options: scores(0, 4), notTestable: true },
      { code: '70968-3', label: 'motor right leg', options: scores(0, 4), notTestable: true },
      { code: '70192-0', label: 'limb ataxia', options: scores(0, 2), notTestable: true },
      { code: '70193-8', label: 'sensory', options: scores(0, 2) },
      { code: '70194-6', label: 'best language', options: scores(0, 3) },
      { code: '70195-3', label: 'dysarthria', options: scores(0, 2), notTestable: true },
      { code: '70196-1', label: 'extinction and inattention', options: scores(0, 2) },
    ],
  },
  {
    kind: 'gcs',
    title: 'GCS',
    items: [
      { code: '9267-6', label: 'eye', options: scores(1, 4), notTestable: true },
      { code: '9270-0', label: 'verbal', options: scores(1, 5), notTestable: true },
      { code: '9268-4', label: 'motor', options: scores(1, 6), notTestable: true },
    ],
  },
]

/** One item's answer: a score, or not testable with its reason. */
export type Answer = { value: number } | { notTestable: FlowsheetNotTestable }

/** The live total. Not-testable items add nothing, and the total then says it's incomplete. */
export function totalOf(def: FlowsheetDefinition, answers: Record<string, Answer>) {
  let total = 0
  let notTestable = 0
  let answered = 0
  for (const item of def.items) {
    const a = answers[item.code]
    if (!a) continue
    answered++
    if ('value' in a) total += a.value
    else notTestable++
  }
  // Every item has a score or a reason, and at least one has a score (#85, 7760817064).
  return { total, notTestable, complete: notTestable === 0, allAnswered: def.items.length > 0 && answered === def.items.length && notTestable < answered }
}

/** "10", or "10, 1 not testable": never a plain total when an item couldn't be scored. */
export function totalLabel(t: { total: number; notTestable: number }): string {
  return t.notTestable === 0 ? String(t.total) : `${t.total}, ${t.notTestable} not testable`
}

/** Who may do what: anyone holding vitals:create saves an assessment; MD and APP set or stop the checks. */
export interface FlowsheetAccess {
  enter: boolean
  order: boolean
  /** May verify an MA's pending entry: RN, MD and APP. */
  verify?: boolean
}

export function flowsheetAccess(roles: readonly string[], has: (permission: string) => boolean): FlowsheetAccess {
  const prescriber = roles.some((r) => r === 'MD' || r === 'APP')
  // RN, MD and APP verify an MA's entry in one tap (#85, 7759991689); the server has the last word.
  const verifier = prescriber || roles.includes('RN')
  return { enter: has('vitals:create'), order: prescriber && has('orders:sign-and-send'), verify: verifier && has('vitals:create') }
}

export function currentFlowsheetAccess(): FlowsheetAccess {
  const real = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__
  return flowsheetAccess(real ? (signedInUser()?.roles ?? []) : ['MD'], hasPermission)
}

const keyOf = (encounterId: string) => `neuro-checks:${encounterId}`

/** The visit's neuro checks, read through Suspense, with how far this device's clock is from the server's. */
export function useNeuroChecks(encounterId: string): NeuroChecks & { skewMs: number } {
  return read(keyOf(encounterId), async () => {
    const checks = (await getNeuroChecks(encounterId)).data as NeuroChecks
    return { ...checks, skewMs: Date.parse(checks.serverTime) - Date.now() }
  })
}

/** Read the checks again on the next render (after a save, or the flowsheet-updated event). */
export function refreshNeuroChecks(encounterId: string): void {
  forget(keyOf(encounterId))
}

export type TimerTone = 'neu' | 'norm' | 'warn' | 'crit'

/** The next-check line: counted down on the server's clock, amber at nextDueAt, red at overdueAt. */
export function nextCheck(checks: NeuroChecks & { skewMs: number }, nowMs: number = Date.now()): { tone: TimerTone; text: string } {
  if (checks.status === 'not-ordered') return { tone: 'neu', text: 'No neuro checks ordered' }
  if (checks.status === 'stopped') return { tone: 'neu', text: 'Neuro checks stopped' }
  const now = nowMs + checks.skewMs
  const due = checks.nextDueAt ? Date.parse(checks.nextDueAt) : undefined
  const overdue = checks.overdueAt ? Date.parse(checks.overdueAt) : undefined
  if (overdue !== undefined && now >= overdue) return { tone: 'crit', text: `Check overdue by ${minutes(now - (due ?? overdue))} min` }
  if (due !== undefined && now >= due) return { tone: 'warn', text: `Check due ${minutes(now - due)} min ago` }
  if (due !== undefined) return { tone: 'norm', text: `Next check due in ${Math.max(1, Math.ceil((due - now) / 60_000))} min` }
  return { tone: 'neu', text: 'Waiting for the first check' }
}

const minutes = (ms: number) => Math.max(0, Math.floor(ms / 60_000))

export type ActionResult = { ok: true } | { ok: false; message: string }

/** Plain words for a failed action: 403 the role may not, 409 or 412 it changed elsewhere. */
export function failureMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Your role can’t do this for this visit.'
    if (error.status === 409 || error.status === 412) return 'This changed on another screen. It has been read again; try once more.'
  }
  return 'That didn’t go through. Try again.'
}

async function attempt(encounterId: string, run: () => Promise<unknown>): Promise<ActionResult> {
  try {
    await run()
    return { ok: true }
  } catch (error) {
    return { ok: false, message: failureMessage(error) }
  } finally {
    refreshNeuroChecks(encounterId)
  }
}

/**
 * Save an assessment: all items or none (#85 7758984629), with its total. `at` is the server's time
 * (this device's clock plus the neuro checks' skew), so a fast clock isn't refused; the key is the
 * review's own, so a retry after a lost answer doesn't record it twice (#674, 7761095710).
 */
export function saveAssessment(encounterId: string, def: FlowsheetDefinition, answers: Record<string, Answer>, at: Date = new Date(), idempotencyKey: string = newIdempotencyKey()): Promise<ActionResult> {
  const t = totalOf(def, answers)
  if (!t.allAnswered) return Promise.resolve({ ok: false, message: 'Score every item, or mark it not testable, with at least one scored, before saving.' })
  const items: FlowsheetItem[] = def.items.map((i) => ({ code: i.code, display: i.label, ...answers[i.code] }))
  return attempt(encounterId, () =>
    recordFlowsheetEntry(encounterId, { flowsheet: def.kind, effectiveAt: at.toISOString(), total: t.total, items }, { 'Idempotency-Key': idempotencyKey }),
  )
}

/** Set (or change) how often the checks are due: MD and APP. */
export function setCheckInterval(encounterId: string, intervalMinutes: NeuroCheckInterval): Promise<ActionResult> {
  return attempt(encounterId, () => setNeuroChecks(encounterId, { intervalMinutes }, { 'Idempotency-Key': newIdempotencyKey() }))
}

/** Stop the checks, with the reason: MD and APP. */
export function stopChecks(encounterId: string, reason: string): Promise<ActionResult> {
  return attempt(encounterId, () => stopNeuroChecks(encounterId, { reason }, { 'Idempotency-Key': newIdempotencyKey() }))
}

export type TrendRange = '6h' | '24h' | 'all'
export const TREND_RANGES: { range: TrendRange; label: string; hours?: number }[] = [
  { range: '6h', label: '6 h', hours: 6 },
  { range: '24h', label: '24 h', hours: 24 },
  { range: 'all', label: 'All' },
]

/** Every read of a patient's entries, so a save or a verification can read them all again. */
const entryKeys = new Map<string, Set<string>>()

/**
 * The patient's entries of one score, across visits, newest first. The window starts on the
 * server's clock (`skewMs` from the neuro checks), never this device's. The history also reads
 * entries marked entered in error, so a correction shows what it replaced.
 */
export function useFlowsheetEntries(patientId: string, kind: FlowsheetKind, range: TrendRange, skewMs: number, includeEnteredInError = false): FlowsheetEntry[] {
  const key = `flowsheet:${patientId}:${kind}:${range}:${includeEnteredInError}`
  entryKeys.set(patientId, (entryKeys.get(patientId) ?? new Set<string>()).add(key))
  return read(key, async () => {
    const hours = TREND_RANGES.find((r) => r.range === range)?.hours
    const from = hours === undefined ? undefined : new Date(Date.now() + skewMs - hours * 3_600_000).toISOString()
    const items: FlowsheetEntry[] = []
    let cursor: string | undefined
    for (let page = 0; page < 20; page++) {
      const res = (await listFlowsheetEntries(patientId, { flowsheet: kind, from, includeEnteredInError: includeEnteredInError || undefined, cursor, limit: 100 })).data as FlowsheetEntryList
      items.push(...res.items)
      cursor = res.nextCursor
      if (!cursor) break
    }
    return items
  })
}

/** Read the patient's entries again on the next render. */
export function refreshFlowsheet(patientId: string): void {
  for (const key of entryKeys.get(patientId) ?? []) forget(key)
  entryKeys.delete(patientId)
}

export interface TrendPoint {
  at: number
  total: number
  complete: boolean
  /** An MA's entry not yet verified: a hollow point, labelled "pending". */
  pending: boolean
  /** False when the server says it can't be compared with the one before (different items tested). */
  comparable: boolean
}

/** The trend's points, oldest first: entries that stand (not entered in error, not replaced by a correction). */
export function trendPoints(entries: FlowsheetEntry[]): TrendPoint[] {
  return entries
    .filter((e) => e.status === 'final' && !e.correctedByEntryId)
    .map((e) => ({ at: Date.parse(e.effectiveAt), total: e.total, complete: e.totalComplete, pending: e.verification === 'pending', comparable: e.comparable !== false }))
    .sort((a, b) => a.at - b.at)
}

/** The warnings still red: the server raised them and neither acknowledged nor withdrew them. */
export function activeWarnings(warnings: FlowsheetWarning[]): FlowsheetWarning[] {
  return warnings.filter((w) => !w.acknowledgedAt && !w.withdrawnAt)
}

/** One Idempotency-Key per entry version, so a retry of the same Verify sends exactly the same request. */
const verifyKeys = new Map<string, string>()

/** Verify an MA's entry in one tap; If-Match is the entry's own version. */
export async function verifyEntry(patientId: string, encounterId: string, entry: FlowsheetEntry): Promise<ActionResult> {
  const id = `${entry.id}:${entry.version}`
  const key = verifyKeys.get(id) ?? newIdempotencyKey()
  verifyKeys.set(id, key)
  try {
    await verifyFlowsheetEntry(entry.id, { 'If-Match': entry.version, 'Idempotency-Key': key })
    return { ok: true }
  } catch (error) {
    return { ok: false, message: failureMessage(error) }
  } finally {
    refreshFlowsheet(patientId)
    refreshNeuroChecks(encounterId)
  }
}
