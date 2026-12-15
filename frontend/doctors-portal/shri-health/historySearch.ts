// SHRI_HEALTH data layer: patient search by history (D125; #525's contract). One search bar: names,
// MRN, phone and date of birth search as today; any other text offers "Search by history", which
// runs only when clicked. Generated client only; no sample data.
//   translateHistory ⇒ createHistorySearchTranslation({ text }, Idempotency-Key): 202, an operation;
//                      polled with backoff, then getHistorySearchTranslation: the filter and the
//                      terms it couldn't map
//   searchByHistory  ⇒ searchPatientsByHistory({ filter, limit: 50, cursor }): a page and the count
// The typed text and the filter stay in memory only, never in an address (D13).
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { createHistorySearchTranslation, getHistorySearchTranslation } from '../../src/api/generated/endpoints/ai/ai'
import { searchPatientsByHistory } from '../../src/api/generated/endpoints/patients/patients'
import { getOperation } from '../../src/api/generated/endpoints/platform/platform'
import type { HistorySearchFilter, HistorySearchResult, HistorySearchTranslation, HistorySearchUnmapped, Operation, PatientSummary } from '../../src/api/generated/model'
import { hasPermission } from './opd'
import { formatTime } from './format'

/** The history option is off unless the build sets VITE_FEATURE_HISTORY_SEARCH=on. */
export function historySearchOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_HISTORY_SEARCH === 'on'
}

/** Whether the signed-in role may search by history (D125: MD, APP, RN and MA by default). */
export function mayHistorySearch(may: (permission: string) => boolean = hasPermission): boolean {
  return may('patients:history-search')
}

export const MIN_TEXT = 3
export const MAX_TEXT = 300

/** True for a phone number, a date of birth or an MRN: the name search's own, never a question. */
export function looksLikeIdentifier(text: string): boolean {
  const q = text.trim()
  const digits = q.replace(/\D/g, '')
  if (/^[+\d\s().-]+$/.test(q) && digits.length >= 7) return true // phone
  if (/^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$/.test(q) || /^\d{4}-\d{2}-\d{2}$/.test(q)) return true // date of birth
  return /^[A-Za-z]{2,6}-?\d{3,}$/.test(q) || /^\d{4,}$/.test(q) // MRN
}

/** One to three words of letters: it may be a name, or a short question ("diabetics on metformin"). */
export function mayBeName(text: string): boolean {
  return /^[\p{L}'’.-]+(?:,?\s+[\p{L}'’.-]+){0,2}$/u.test(text.trim())
}

/**
 * The text the history option offers, or null when it shouldn't appear. A phone, date of birth or
 * MRN never gets it; what may be a name gets it only when the name search found nobody (D125: names
 * search as today); anything else always does.
 */
export function historyOffer(text: string, opts: { on: boolean; may: boolean; nameMatches?: number }): string | null {
  const q = text.trim()
  if (!opts.on || !opts.may || q.length < MIN_TEXT || q.length > MAX_TEXT) return null
  if (looksLikeIdentifier(q)) return null
  if (mayBeName(q) && (opts.nameMatches ?? 0) > 0) return null
  return q
}

/** Why a call didn't go through, one case per answer the contract defines. */
export type HistoryProblem =
  | { kind: 'forbidden' } // 403: the role lacks the permission, or the switch is off for it
  | { kind: 'switched-off'; feature: string } // 409 feature-disabled
  | { kind: 'in-progress' } // 409 idempotency-request-in-progress
  | { kind: 'invalid' } // 422: an empty filter, or a code not in our tables
  | { kind: 'rate-limited'; at?: string } // 429; `at` is when a search may run again (from Retry-After), an instant
  | { kind: 'bad-cursor' } // 400 invalid-cursor
  | { kind: 'session-expired' } // 401
  | { kind: 'timeout' }
  | { kind: 'unavailable' } // the translation failed
  | { kind: 'offline' }
  | { kind: 'error' }

export function historyProblem(err: unknown): HistoryProblem {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  if (err.networkError) return { kind: 'offline' }
  switch (err.status) {
    case 400:
      return err.code === 'invalid-cursor' ? { kind: 'bad-cursor' } : { kind: 'invalid' }
    case 401:
      return { kind: 'session-expired' }
    case 403:
      return { kind: 'forbidden' }
    case 409: {
      if (err.code === 'idempotency-request-in-progress') return { kind: 'in-progress' }
      const feature = (err.problem as { feature?: unknown }).feature
      return { kind: 'switched-off', feature: typeof feature === 'string' ? feature : 'history-search' }
    }
    case 422:
      return { kind: 'invalid' }
    case 429: {
      const seconds = err.retryAfterSeconds()
      return seconds === null ? { kind: 'rate-limited' } : { kind: 'rate-limited', at: new Date(Date.now() + seconds * 1000).toISOString() }
    }
    default:
      return { kind: 'error' }
  }
}

/** The switch's name as the admin screen shows it. */
const SWITCH_NAMES: Record<string, string> = { 'history-search': 'History search', ai: 'AI features' }

/** The words the bar shows for each problem; `forbidden` hides the option instead. */
export function historyProblemText(p: HistoryProblem): string {
  switch (p.kind) {
    case 'forbidden':
      return 'History search isn’t available for your role.'
    case 'switched-off':
      return `Your clinic has turned off “${SWITCH_NAMES[p.feature] ?? p.feature}”. Ask your administrator if you need it.`
    case 'in-progress':
      return 'The same search is still running. Wait a moment and try again.'
    case 'invalid':
      return 'This search can’t run: it needs at least one criterion, and every code must be one we know. Change the criteria and try again.'
    case 'rate-limited':
      return p.at ? `You’ve reached the hourly limit for history searches. You can search again at ${formatTime(p.at)}.` : 'You’ve reached the hourly limit for history searches. Try again later.'
    case 'bad-cursor':
      return 'This page of results has expired. Run the search again.'
    case 'session-expired':
      return 'Your session ended. Sign in again to continue.'
    case 'timeout':
      return 'Reading the question is taking too long. Try again in a moment.'
    case 'unavailable':
      return 'The question couldn’t be read right now. Try again, or search by name.'
    case 'offline':
      return 'Couldn’t reach the server. Check your connection and try again.'
    case 'error':
      return 'Something went wrong. Try again.'
  }
}

/** Retry makes sense for these; the others need the user to change something first. */
export function canRetry(p: HistoryProblem): boolean {
  return ['in-progress', 'timeout', 'unavailable', 'offline', 'error', 'bad-cursor'].includes(p.kind)
}

export type Translation = { filter: HistorySearchFilter; unmapped: HistorySearchUnmapped[] }
export type TranslateOutcome = { kind: 'ok'; translation: Translation } | { kind: 'problem'; problem: HistoryProblem }

/** Backoff between operation reads (milliseconds), then a timeout: about 30 seconds in all. */
export const POLL_SCHEDULE = [500, 1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000]
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Turns the typed text into a structured filter (the AI only translates, D125). */
export async function translateHistory(text: string, wait: (ms: number) => Promise<unknown> = pause): Promise<TranslateOutcome> {
  try {
    const res = await createHistorySearchTranslation({ text: text.trim() }, { 'Idempotency-Key': newIdempotencyKey() })
    let op = res.data as Operation
    for (const ms of POLL_SCHEDULE) {
      if (op.status !== 'queued' && op.status !== 'running') break
      await wait(ms)
      op = (await getOperation(op.id)).data as Operation
    }
    if (op.status === 'queued' || op.status === 'running') return { kind: 'problem', problem: { kind: 'timeout' } }
    if (op.status !== 'succeeded' || !op.result) return { kind: 'problem', problem: { kind: 'unavailable' } }
    const t = (await getHistorySearchTranslation(op.result.id)).data as HistorySearchTranslation
    return { kind: 'ok', translation: { filter: t.filter as HistorySearchFilter, unmapped: t.unmapped ?? [] } }
  } catch (err) {
    return { kind: 'problem', problem: historyProblem(err) }
  }
}

/** True when the filter has no criterion left (the server refuses it, 422). */
export function emptyFilter(f: HistorySearchFilter): boolean {
  return !f.conditions?.length && !f.medications?.length && !f.labs?.length && !f.visitReasons?.length
}

export const PAGE_SIZE = 50

export type SearchOutcome =
  | { kind: 'ok'; patients: PatientSummary[]; count: number; nextCursor?: string }
  | { kind: 'problem'; problem: HistoryProblem }

/** One page of patients matching the filter, with the count of every match (restricted charts left out). */
export async function searchByHistory(filter: HistorySearchFilter, cursor?: string): Promise<SearchOutcome> {
  try {
    const res = await searchPatientsByHistory({ filter, limit: PAGE_SIZE, ...(cursor ? { cursor } : {}) })
    const page = res.data as HistorySearchResult
    return { kind: 'ok', patients: page.items, count: page.count, ...(page.nextCursor ? { nextCursor: page.nextCursor } : {}) }
  } catch (err) {
    return { kind: 'problem', problem: historyProblem(err) }
  }
}

/** The two calls the bar makes; the development preview passes stand-ins, the app the real ones. */
export interface HistorySearchData {
  translate: (text: string) => Promise<TranslateOutcome>
  search: (filter: HistorySearchFilter, cursor?: string) => Promise<SearchOutcome>
}
export const REAL_HISTORY_SEARCH: HistorySearchData = { translate: (t) => translateHistory(t), search: searchByHistory }

const REST = 'showing all matches for the rest.'

/**
 * One plain line for a term the search couldn't use (Vimal on #85, 8 Dec): never a silent empty
 * list. The translation sends the words typed with its reason in brackets ("over 65 (age)"); the
 * reason, or else `kind`, picks the line, and anything unknown gets the generic one.
 */
export function unmappedLine(u: HistorySearchUnmapped): string {
  const m = u.term.match(/^(.*?)\s*\(([^()]*)\)\s*$/)
  const words = (m ? m[1] : u.term)?.trim() || u.term.trim()
  const reason = (m ? m[2] : u.kind)?.trim().toLowerCase() ?? ''
  if (/^age\b/.test(reason)) return `I can’t search by age yet; ${REST}`
  if (/^(sex|gender)\b/.test(reason)) return `I can’t search by sex yet; ${REST}`
  if (/^not on\b|negation|exclu/.test(reason)) return `I can’t search for patients not on a medicine yet (“${words}”); ${REST}`
  if (/appointment/.test(reason)) return `I can’t search by appointments yet; ${REST}`
  const cls = reason.match(/drug class(?:\W+(?:one medicine to )?try:?\s*(.+))?/)
  if (cls) {
    const tryOne = cls[1] ? `try one medicine, such as ${cls[1].trim()}` : 'try one medicine instead'
    return `I can’t search by a drug class yet (“${words}”); ${tryOne}. Showing all matches for the rest.`
  }
  return `I can’t search for “${words}” yet; ${REST}`
}

/** True when the filter has a date window, so widening the dates is worth suggesting. */
export function hasDates(f: HistorySearchFilter): boolean {
  return Boolean(f.visitReasonsFrom || f.visitReasonsTo || f.labs?.some((l) => l.from || l.to))
}
