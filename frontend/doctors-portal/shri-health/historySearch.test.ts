import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import {
  POLL_SCHEDULE,
  canRetry,
  emptyFilter,
  hasDates,
  unmappedLine,
  historyOffer,
  historyProblem,
  historyProblemText,
  historySearchOn,
  looksLikeIdentifier,
  mayHistorySearch,
  searchByHistory,
  translateHistory,
} from './historySearch'

// Search by history (D125; #525's contract): the offer, the translation's polling, the search's
// pages and how each answer reads. Plain stand-ins for the generated client. Synthetic only.
const calls = { create: [] as unknown[][], ops: 0, get: [] as unknown[], search: [] as unknown[] }
let createAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'succeeded', result: { id: 't1' } } })
let opAnswers: Array<() => Promise<unknown>> = []
let searchAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 200, data: { items: [], count: 0 } })
vi.mock('../../src/api/generated/endpoints/ai/ai', () => ({
  createHistorySearchTranslation: (...a: unknown[]) => {
    calls.create.push(a)
    return createAnswer()
  },
  getHistorySearchTranslation: (id: unknown) => {
    calls.get.push(id)
    return Promise.resolve({ status: 200, data: { id, filter: { conditions: [{ code: 'E11' }] }, unmapped: [{ term: 'smokers', kind: 'unknown' }] } })
  },
}))
vi.mock('../../src/api/generated/endpoints/platform/platform', () => ({
  getOperation: () => {
    calls.ops++
    return (opAnswers.shift() ?? (() => Promise.resolve({ status: 200, data: { id: 'op1', status: 'running' } })))()
  },
}))
vi.mock('../../src/api/generated/endpoints/patients/patients', () => ({
  searchPatientsByHistory: (body: unknown) => {
    calls.search.push(body)
    return searchAnswer()
  },
}))

const problem = (status: number, code: string, extra: Record<string, unknown> = {}) => new ApiError({ type: 'about:blank', title: code, status, code, ...extra } as never, new Headers())
const noWait = () => Promise.resolve()

beforeEach(() => {
  calls.create = []
  calls.ops = 0
  calls.get = []
  calls.search = []
  opAnswers = []
  createAnswer = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'succeeded', result: { id: 't1' } } })
})

describe('the offer (D125)', () => {
  it('is off unless VITE_FEATURE_HISTORY_SEARCH is on, and needs patients:history-search', () => {
    expect(historySearchOn({})).toBe(false)
    expect(historySearchOn({ VITE_FEATURE_HISTORY_SEARCH: 'on' })).toBe(true)
    expect(mayHistorySearch((p) => p === 'patients:history-search')).toBe(true)
    expect(mayHistorySearch(() => false)).toBe(false)
  })
  it.each(['RFM-000003', '04/12/1969', '1969-04-12', '(408) 555-0142'])('never offers "%s" (an MRN, date of birth or phone)', (q) => {
    expect(looksLikeIdentifier(q)).toBe(true)
    expect(historyOffer(q, { on: true, may: true })).toBeNull()
  })
  it.each(['Linda Thompson', 'thompson, linda', "O'Brien", 'diabetics on metformin'])('offers "%s" only when the name search found nobody', (q) => {
    expect(historyOffer(q, { on: true, may: true, nameMatches: 2 })).toBeNull()
    expect(historyOffer(q, { on: true, may: true, nameMatches: 0 })).toBe(q)
  })
  it('offers any other text, trimmed, 3 to 300 characters', () => {
    expect(historyOffer('  diabetics with an A1c over 9 last year ', { on: true, may: true })).toBe('diabetics with an A1c over 9 last year')
    expect(historyOffer('on metformin and lisinopril', { on: false, may: true })).toBeNull()
    expect(historyOffer('on metformin and lisinopril', { on: true, may: false })).toBeNull()
    expect(historyOffer('a1', { on: true, may: true })).toBeNull()
    expect(historyOffer(`${'x '.repeat(160)}`, { on: true, may: true })).toBeNull()
  })
})

describe('translateHistory', () => {
  it('sends the text with an Idempotency-Key, polls with backoff, then reads the filter', async () => {
    createAnswer = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'queued' } })
    opAnswers = [() => Promise.resolve({ status: 200, data: { id: 'op1', status: 'running' } }), () => Promise.resolve({ status: 200, data: { id: 'op1', status: 'succeeded', result: { id: 't1' } } })]
    const waits: number[] = []
    const out = await translateHistory(' diabetics ', (ms) => {
      waits.push(ms)
      return Promise.resolve()
    })
    expect(out).toEqual({ kind: 'ok', translation: { filter: { conditions: [{ code: 'E11' }] }, unmapped: [{ term: 'smokers', kind: 'unknown' }] } })
    expect(calls.create[0]?.[0]).toEqual({ text: 'diabetics' })
    expect((calls.create[0]?.[1] as Record<string, string>)['Idempotency-Key']).toMatch(/\S/)
    expect(waits).toEqual(POLL_SCHEDULE.slice(0, 2))
    expect(calls.get).toEqual(['t1'])
  })
  it('times out after the schedule, and a failed operation is unavailable', async () => {
    createAnswer = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'queued' } })
    expect(await translateHistory('diabetics', noWait)).toEqual({ kind: 'problem', problem: { kind: 'timeout' } })
    expect(calls.ops).toBe(POLL_SCHEDULE.length)
    createAnswer = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'failed' } })
    expect(await translateHistory('diabetics', noWait)).toEqual({ kind: 'problem', problem: { kind: 'unavailable' } })
  })
  it('reads a switched-off clinic', async () => {
    createAnswer = () => Promise.reject(problem(409, 'feature-disabled', { feature: 'history-search' }))
    expect(await translateHistory('diabetics', noWait)).toEqual({ kind: 'problem', problem: { kind: 'switched-off', feature: 'history-search' } })
  })
})

describe('searchByHistory', () => {
  it('asks for 50 at a time, passes the cursor, and returns the count', async () => {
    searchAnswer = () => Promise.resolve({ status: 200, data: { items: [{ id: 'p1' }], count: 137, nextCursor: 'c2' } })
    expect(await searchByHistory({ conditions: [{ code: 'E11' }] }, 'c1')).toEqual({ kind: 'ok', patients: [{ id: 'p1' }], count: 137, nextCursor: 'c2' })
    expect(calls.search[0]).toEqual({ filter: { conditions: [{ code: 'E11' }] }, limit: 50, cursor: 'c1' })
  })
  it('turns a refusal into a problem, never sample data', async () => {
    searchAnswer = () => Promise.reject(problem(429, 'rate-limited'))
    expect(await searchByHistory({ conditions: [{ code: 'E11' }] })).toEqual({ kind: 'problem', problem: { kind: 'rate-limited' } })
  })
})

describe('problems', () => {
  it.each([
    [400, 'invalid-cursor', 'bad-cursor'],
    [401, 'session-expired', 'session-expired'],
    [403, 'permission-denied', 'forbidden'],
    [409, 'feature-disabled', 'switched-off'],
    [409, 'idempotency-request-in-progress', 'in-progress'],
    [422, 'business-rule-violation', 'invalid'],
    [429, 'rate-limited', 'rate-limited'],
    [500, 'internal-error', 'error'],
  ])('%i %s reads as %s', (status, code, kind) => {
    const p = historyProblem(problem(status, code))
    expect(p.kind).toBe(kind)
    expect(historyProblemText(p)).toMatch(/\w/)
  })
  it('names the switch, gives the hourly limit, and retries only what a retry can fix', () => {
    expect(historyProblemText({ kind: 'switched-off', feature: 'history-search' })).toContain('“History search”')
    expect(historyProblemText({ kind: 'rate-limited' })).toContain('hourly limit for history searches. Try again later.')
    expect(canRetry({ kind: 'timeout' })).toBe(true)
    expect(canRetry({ kind: 'rate-limited' })).toBe(false)
    expect(canRetry({ kind: 'invalid' })).toBe(false)
  })
  it('knows an empty filter', () => {
    expect(emptyFilter({})).toBe(true)
    expect(emptyFilter({ conditions: [], visitReasons: [] })).toBe(true)
    expect(emptyFilter({ visitReasons: ['headache'] })).toBe(false)
  })
})

describe('terms it can’t search (Vimal on #85, 8 Dec)', () => {
  it.each([
    [{ term: 'over 65 (age)', kind: 'age' }, 'I can’t search by age yet; showing all matches for the rest.'],
    [{ term: 'women (sex)', kind: 'sex' }, 'I can’t search by sex yet; showing all matches for the rest.'],
    [{ term: 'not on insulin (not on)', kind: 'negation' }, 'I can’t search for patients not on a medicine yet (“not on insulin”); showing all matches for the rest.'],
    [{ term: 'booked next week (appointments)', kind: 'appointment' }, 'I can’t search by appointments yet; showing all matches for the rest.'],
    [{ term: 'statins (drug class; try atorvastatin)', kind: 'drug-class' }, 'I can’t search by a drug class yet (“statins”); try one medicine, such as atorvastatin. Showing all matches for the rest.'],
    [{ term: 'statins (drug class)', kind: 'drug-class' }, 'I can’t search by a drug class yet (“statins”); try one medicine instead. Showing all matches for the rest.'],
    [{ term: 'smokers', kind: 'unknown' }, 'I can’t search for “smokers” yet; showing all matches for the rest.'],
    [{ term: 'over 65', kind: 'age' }, 'I can’t search by age yet; showing all matches for the rest.'],
  ])('%o reads as one plain line', (u, line) => {
    expect(unmappedLine(u)).toBe(line)
  })
  it('knows when the criteria carry dates', () => {
    expect(hasDates({ conditions: [{ code: 'E11' }] })).toBe(false)
    expect(hasDates({ labs: [{ code: '4548-4', from: '2025-01-01' }] })).toBe(true)
    expect(hasDates({ visitReasons: ['headache'], visitReasonsTo: '2025-06-01' })).toBe(true)
  })
})
