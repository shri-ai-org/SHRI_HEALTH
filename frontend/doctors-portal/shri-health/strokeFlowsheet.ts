// SHRI_HEALTH data layer: the stroke flowsheet panel (W8, #85 7758807707 and 7758984629; contract
// #668). The next neuro check (getNeuroChecks), saving an assessment (recordFlowsheetEntry), and
// setting or stopping the check interval (setNeuroChecks, stopNeuroChecks; MD and APP only).
// Generated client only. The NIHSS and GCS item lists are copied from the contract (#670).
import { API_BASE, ApiError, newIdempotencyKey } from '../../src/api/client'
import { createFlowsheetSummary, getFlowsheetSummary } from '../../src/api/generated/endpoints/ai/ai'
import {
  acknowledgeFlowsheetWarning,
  getNeuroChecks,
  listFlowsheetEntries,
  recordFlowsheetEntry,
  setNeuroChecks,
  stopNeuroChecks,
  verifyFlowsheetEntry,
} from '../../src/api/generated/endpoints/encounters/encounters'
import type { FlowsheetEntry, FlowsheetEntryList, FlowsheetItem, FlowsheetKind, FlowsheetSummary, FlowsheetWarning, Operation, NeuroCheckInterval, NeuroChecks } from '../../src/api/generated/model'

import { hasPermission, signedInUser } from './opd'
import { finished } from './aiChart'
import { AiFeatureDown } from './aiStatus'
import { forget, read } from './resource'

// The item lists, an answer and the live total are shared with the front office (src/features/flowsheet/scoring.ts).
export { FLOWSHEET_DEFINITIONS, totalLabel, totalOf, type Answer, type FlowsheetDefinition, type ScoreItem } from '../../src/features/flowsheet/scoring'
import { totalOf, type Answer, type FlowsheetDefinition } from '../../src/features/flowsheet/scoring'

/** Who may do what: anyone holding vitals:create saves an assessment; MD and APP set or stop the checks. */
export interface FlowsheetAccess {
  enter: boolean
  order: boolean
  /** May verify an MA's pending entry: RN, MD and APP. */
  verify?: boolean
  /** May ask for the AI trend summary: MD and APP. */
  summary?: boolean
  /** May acknowledge a red warning: the doctor, MD and APP. */
  acknowledge?: boolean
}

export function flowsheetAccess(roles: readonly string[], has: (permission: string) => boolean): FlowsheetAccess {
  const prescriber = roles.some((r) => r === 'MD' || r === 'APP')
  // RN, MD and APP verify an MA's entry in one tap (#85, 7759991689); the server has the last word.
  const verifier = prescriber || roles.includes('RN')
  return { enter: has('vitals:create'), order: prescriber && has('orders:sign-and-send'), verify: verifier && has('vitals:create'), summary: prescriber, acknowledge: prescriber }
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

/** Read the checks again on the next render (after a save, or a flowsheet event on the stream). */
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

/**
 * A warning's headline and detail, worked out from the two totals it carries rather than from its rule name,
 * so the words always match the numbers. NIHSS: lower is better; GCS: higher is better.
 */
export function warningWording(
  w: Pick<FlowsheetWarning, 'flowsheet' | 'best' | 'latest'>,
  time: (iso: string) => string,
): { headline: string; detail: string } {
  const nihss = w.flowsheet === 'nihss'
  const name = nihss ? 'NIHSS' : 'GCS'
  const diff = w.latest.total - w.best.total
  const points = (n: number) => `${n} ${n === 1 ? 'point' : 'points'}`
  const worse = nihss ? diff > 0 : diff < 0
  const headline =
    diff === 0
      ? `${name} unchanged from the visit’s best`
      : `${name} ${worse ? 'worse' : 'better'}: ${diff > 0 ? 'up' : 'down'} ${points(Math.abs(diff))} from the visit’s best`
  const detail = `Best so far ${w.best.total} (${nihss ? 'lowest' : 'highest'}) at ${time(w.best.effectiveAt)} · now ${w.latest.total} at ${time(w.latest.effectiveAt)}`
  return { headline, detail }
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

/** One Idempotency-Key per warning, so a retried Acknowledge sends exactly the same request. */
const acknowledgeKeys = new Map<string, string>()

/** Acknowledge a red warning; it stays red until the server answers with acknowledgedAt. */
export async function acknowledgeWarning(encounterId: string, warningId: string): Promise<ActionResult> {
  const key = acknowledgeKeys.get(warningId) ?? newIdempotencyKey()
  acknowledgeKeys.set(warningId, key)
  return attempt(encounterId, () => acknowledgeFlowsheetWarning(warningId, { 'Idempotency-Key': key }))
}

/**
 * Live updates for the panel: the event stream says when anyone saves, verifies or corrects an
 * entry. While the stream is down, the neuro checks are read every 15 seconds, and the entries are
 * read again only when `entriesChangedAt` moves (#85, 7759991689).
 */
/** The flowsheet events on the stream (EVENTS.md rows 108–110, `flowsheets_service._announce`). */
export const FLOWSHEET_EVENTS = ['flowsheet.entry-saved', 'flowsheet.entry-verified', 'flowsheet.updated'] as const

export function watchFlowsheet(encounterId: string, patientId: string, onChange: () => void): () => void {
  const changed = () => {
    refreshNeuroChecks(encounterId)
    refreshFlowsheet(patientId)
    onChange()
  }
  let last: string | undefined
  let timer: number | undefined
  const fallback = async () => {
    try {
      const checks = (await getNeuroChecks(encounterId)).data as NeuroChecks
      if (last !== undefined && checks.entriesChangedAt !== last) changed()
      last = checks.entriesChangedAt
    } catch {
      // A failed read waits for the next 15 seconds.
    }
  }
  const down = () => {
    if (timer !== undefined) return
    void fallback()
    timer = window.setInterval(() => void fallback(), 15_000)
  }
  const up = () => {
    if (timer !== undefined) window.clearInterval(timer)
    timer = undefined
  }
  const source = typeof EventSource !== 'undefined' ? new EventSource(`${API_BASE}/events/stream`) : null
  if (source) {
    // The events the backend sends (EVENTS.md rows 108–110); one that names another visit is ignored.
    const mine = (e: Event) => {
      try {
        const data = JSON.parse((e as MessageEvent<string>).data) as { encounterId?: string }
        if (data.encounterId && data.encounterId !== encounterId) return
      } catch {
        // No body to read: refresh to be safe.
      }
      changed()
    }
    for (const name of FLOWSHEET_EVENTS) source.addEventListener(name, mine)
    source.addEventListener('stream.reset', changed)
    source.onopen = up
    source.onerror = down
  } else down()
  return () => {
    up()
    source?.close()
  }
}

export type SummaryResult = { kind: 'summary'; summary: FlowsheetSummary } | { kind: 'hidden' } | { kind: 'error'; message: string }

/**
 * The AI trend summary, made by our backend through the AI gateway from verified entries only
 * (D127; #85, 7760817064). Nothing is computed here. MD and APP only; hidden where AI is off
 * (409 feature-disabled) or the role may not (403).
 */
export async function askForSummary(encounterId: string): Promise<SummaryResult> {
  try {
    // The backend makes it as an operation (202), as the chart summary; then the summary is read.
    const op = (await createFlowsheetSummary({ encounterId }, { 'Idempotency-Key': newIdempotencyKey() })).data as Operation
    const id = await finished(op, 'AI trend summary')
    return { kind: 'summary', summary: (await getFlowsheetSummary(id)).data as FlowsheetSummary }
  } catch (error) {
    if (error instanceof ApiError && (error.status === 403 || (error.status === 409 && error.code === 'feature-disabled'))) return { kind: 'hidden' }
    if (error instanceof AiFeatureDown) return { kind: 'error', message: error.message }
    return { kind: 'error', message: failureMessage(error) }
  }
}
